# -*- coding: utf-8 -*-
"""Confirmação única da consulta (tarefa T6, decisões D11 e D12).

Antes eram três campos para a mesma pergunta — "o paciente vem?" —, um em
cada módulo: `gz_confirmada` na automação, `wl_confirmacao` no WhatsApp e
`gz_confirmada_paciente` no portal. A recepção não sabia em qual confiar e
não tinha como registrar "confirmei por telefone".

Agora o selo é um só, no `gz_clinica`, gravado por um método só:
`gz_marcar_confirmacao(situacao, canal)`.

Rodar: --test-tags gz_up_t6
"""
from datetime import datetime

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

FUSO = "America/Sao_Paulo"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t6")
class TestConfirmacaoUnica(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        # Configuração fixada: o teste não depende da base em que roda.
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.gz_validar_agenda_profissional = False
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dr. Confirmação T6", "company_id": cls.empresa.id})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Confirmação T6", "is_paciente": True})
        cls.recepcao = cls.env["res.users"].create({
            "name": "Recepção T6",
            "login": "t6_recepcao_confirmacao",
            "company_id": cls.empresa.id,
            "company_ids": [Command.set(cls.empresa.ids)],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref("gz_clinica.group_recepcao").id,
            ])],
        })

    def _consulta(self, dia=15):
        # Data longe no futuro: agendar no passado é recusado.
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.profissional.id,
            "company_id": self.empresa.id,
            "data_hora": datetime(2030, 3, dia, 12, 0),
        })

    # ── D11: um dono só ──────────────────────────────────────────────
    def test_campo_de_um_dono_so(self):
        """Vermelho nº 2: `gz_confirmada` é do `gz_clinica`, e só dele.

        Na onda 0 o campo era declarado nos dois módulos (o `gz_clinica`
        já tinha a declaração; a automação ainda também). A T6 tira a
        declaração da automação: o certificado (`ir.model.data`) que
        sobra é o do `gz_clinica`, e os valores de seleção continuam lá
        — nenhuma confirmação se perde quando a automação sai.
        """
        Campos = self.env["ir.model.fields"]
        Consulta = self.env["gz.clinica.consulta"]
        for nome in ("gz_confirmada", "gz_confirmada_em", "gz_confirmada_canal"):
            campo = Campos._get("gz.clinica.consulta", nome)
            self.assertEqual(
                campo.modules, "gz_clinica",
                "%s ainda declarado fora do gz_clinica: %s" % (nome, campo.modules))
            self.assertEqual(
                set(Consulta._fields[nome]._modules), {"gz_clinica"},
                "%s: a automação não pode mais declarar o campo" % nome)

        campo = Campos._get("gz.clinica.consulta", "gz_confirmada")
        valores = campo.selection_ids
        self.assertEqual(
            set(valores.mapped("value")),
            {"aguardando", "confirmada", "desmarcou"})
        modulos = {
            xid.split(".")[0]
            for xids in valores._get_external_ids().values() for xid in xids}
        self.assertEqual(
            modulos, {"gz_clinica"},
            "Valores de seleção presos a outro módulo: se ele sair, o "
            "Odoo apaga o valor e a coluna perde o dado")

    def test_confirmacao_fica_no_historico(self):
        """O contrato §3.2 pede `tracking`: quem mudou e quando aparece no
        histórico da consulta, sem o código de cada canal postar à mão."""
        consulta = self._consulta()
        self.assertTrue(consulta._fields["gz_confirmada"].tracking)
        # O rastreamento é gravado no pré-commit da transação, e o Odoo não
        # rastreia o registro criado na MESMA transação: fecha-se a da
        # criação antes, como na vida real (agendar e, depois, confirmar).
        self.env.flush_all()
        self.env.cr.precommit.run()
        consulta.with_user(self.recepcao).gz_marcar_confirmacao(
            "confirmada", "telefone")
        self.env.flush_all()
        self.env.cr.precommit.run()
        rastros = self.env["mail.tracking.value"].search([
            ("mail_message_id.model", "=", "gz.clinica.consulta"),
            ("mail_message_id.res_id", "=", consulta.id),
            ("field_id.name", "in", ("gz_confirmada", "gz_confirmada_canal")),
        ])
        self.assertEqual(
            set(rastros.mapped("field_id.name")),
            {"gz_confirmada", "gz_confirmada_canal"},
            "A confirmação e o canal não ficaram no histórico")
        self.assertEqual(rastros.mail_message_id.author_id,
                         self.recepcao.partner_id)

    # ── D12: o método único ──────────────────────────────────────────
    def test_confirmado_por_telefone_grava_canal_telefone(self):
        """Vermelho nº 6: a recepção registra a ligação com um clique."""
        consulta = self._consulta()
        consulta.with_user(self.recepcao).action_gz_confirmar_telefone()
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        self.assertEqual(consulta.gz_confirmada_canal, "telefone")
        self.assertTrue(consulta.gz_confirmada_em)

    def test_marcar_grava_situacao_canal_e_quando(self):
        consulta = self._consulta()
        self.assertTrue(consulta.gz_marcar_confirmacao("desmarcou", "app"))
        self.assertEqual(consulta.gz_confirmada, "desmarcou")
        self.assertEqual(consulta.gz_confirmada_canal, "app")
        self.assertTrue(consulta.gz_confirmada_em)

    def test_aguardando_nao_tem_data_de_resposta(self):
        """"Confirmada em" é quando o paciente RESPONDEU. Pedir de novo
        (aguardando) apaga a data antiga, senão a tela mostraria uma
        resposta que não existe."""
        consulta = self._consulta()
        consulta.gz_marcar_confirmacao("confirmada", "portal")
        consulta.gz_marcar_confirmacao("aguardando", "whatsapp")
        self.assertEqual(consulta.gz_confirmada, "aguardando")
        self.assertEqual(consulta.gz_confirmada_canal, "whatsapp")
        self.assertFalse(consulta.gz_confirmada_em)

    def test_situacao_ou_canal_desconhecido_e_recusado(self):
        consulta = self._consulta()
        with self.assertRaisesRegex(UserError, "Situação de confirmação"):
            consulta.gz_marcar_confirmacao("talvez", "telefone")
        with self.assertRaisesRegex(UserError, "Canal de confirmação"):
            consulta.gz_marcar_confirmacao("confirmada", "pombo")
        self.assertFalse(consulta.gz_confirmada)

    def test_consulta_encerrada_nao_recebe_confirmacao(self):
        """"Sim" que chega depois do cancelamento não ressuscita a vaga."""
        consulta = self._consulta()
        consulta._gz_mudar_estado("cancelada")
        with self.assertRaisesRegex(UserError, "não se aplica"):
            consulta.gz_marcar_confirmacao("confirmada", "telefone")
        self.assertFalse(consulta.gz_confirmada)

    def test_confirmacao_nao_e_copiada(self):
        consulta = self._consulta()
        consulta.gz_marcar_confirmacao("confirmada", "telefone")
        copia = consulta.copy({"data_hora": datetime(2030, 3, 18, 12, 0)})
        self.assertFalse(copia.gz_confirmada)
        self.assertFalse(copia.gz_confirmada_canal)
        self.assertFalse(copia.gz_confirmada_em)
