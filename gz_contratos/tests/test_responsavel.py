# -*- coding: utf-8 -*-
"""Dono da atividade do contrato: assinatura vencida e efeito falhou vão a usuário interno, nunca
ao Usuário Público (decisao_admin §3: F5). Dona: AD1C (onda a1).

No fluxo do site o termo é criado em `sudo()` pela sessão do visitante: `create_uid` é o Usuário
Público (arquivado e sem grupo interno) e o `responsavel_id` do pedido nasce com o mesmo usuário
(padrão `env.user`). A atividade ia para ele — e ninguém a via.

Ordem de `gz.contrato._gz_responsavel_atividade()` (decisao_admin §2.6): `create_uid` se interno e
ativo; senão o `responsavel_id` do pedido (mesma condição); senão `base.user_admin`.
Rodar: --test-tags gz_up_ad1c
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

CPF = "529.982.247-25"
# Esperados no teste: o PDF de teste não é um PDF de verdade (montagem do assinado registra a
# falha, pré-existente na linha de base) e o efeito "inexistente" falha de propósito.
LOGS_ESPERADOS = ("odoo.addons.gz_sign.models.gz_sign_pdf", "odoo.addons.gz_contratos.models.contrato")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad1c")
class TestResponsavelAtividade(TransactionCase):
    """Testes da tarefa AD1C."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.link_email", "True")
        cls.rep = cls.env["res.partner"].create(
            {"name": "Representante F5", "email": "rep.f5@convsul.test"})
        # FE1 (19/10/2026): o representante é da empresa do contrato. O site cria o contrato na
        # sessão do Usuário Público: a empresa padrão dele é a principal.
        for empresa in cls.env.company | cls.env.ref("base.public_user").company_id:
            empresa.write({"gz_contratos_representante_id": cls.rep.id,
                           "gz_contratos_representante_cargo": "Sócio"})
        cls.tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo F5", "codigo": "TF5", "ordem": "sequencial"})
        cls.modelo = cls.env["gz.contrato.modelo"].create(
            {"name": "Termo F5", "tipo_id": cls.tipo.id})
        cls.versao = cls.env["gz.contrato.modelo.versao"].create({
            "modelo_id": cls.modelo.id,
            "corpo": "<p>Contratante {{ contratante.nome }}, CPF "
                     "{{ contratante.cpf }}.</p>"})
        cls.versao.action_publicar()
        cls.tipo.modelo_id = cls.modelo
        cls.publico = cls.env.ref("base.public_user")
        cls.admin = cls.env.ref("base.user_admin")
        grupos = [cls.env.ref("base.group_user").id,
                  cls.env.ref("gz_contratos.group_gz_contrato_user").id]
        cls.recepcao = cls.env["res.users"].create({
            "name": "Recepção F5", "login": "recepcao_f5_t",
            "group_ids": [(6, 0, grupos)]})
        cls.criador = cls.env["res.users"].create({
            "name": "Criador F5", "login": "criador_f5_t",
            "group_ids": [(6, 0, grupos)]})

    def _contrato(self, usuario):
        """Contrato e pedido criados em `sudo()` na sessão de `usuario` — como o site faz com o
        Usuário Público: `create_uid` e `responsavel_id` do pedido ficam com ele."""
        env = self.env(user=usuario.id, su=True)
        contrato = env["gz.contrato"].create({
            "tipo_id": self.tipo.id, "parte_ids": [(0, 0, {
                "papel": "contratante", "nome": "Maria F5", "documento": CPF,
                "email": "maria.f5@t.com"})]})
        contrato.action_criar_pedido_assinatura()
        contrato.request_id.action_enviar()
        return contrato.with_env(self.env), contrato.request_id.with_env(self.env)

    def _vencer(self, pedido):
        pedido.validade = fields.Date.today() - timedelta(days=1)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertEqual(pedido.state, "vencido")

    def _atividade(self, contrato, resumo):
        atividades = contrato.activity_ids.filtered(lambda a: a.summary == resumo)
        self.assertEqual(len(atividades), 1, "Uma atividade \"%s\"" % resumo)
        return atividades

    def _falhar_efeito(self, contrato, pedido):
        # Efeito cujo módulo não está instalado: falha SEM desfazer a assinatura
        # (mesmo recurso de test_contratos.py::test_efeito_que_falha_fica_pendente).
        self.env.cr.execute("UPDATE gz_contrato_tipo SET efeito = 'inexistente' "
                            "WHERE id = %s", (self.tipo.id,))
        self.tipo.invalidate_recordset()
        contrato.invalidate_recordset()
        with mute_logger(*LOGS_ESPERADOS):
            for signatario in pedido.signatario_ids.sorted("sequence"):
                signatario._gz_registrar_assinatura(aceite=signatario.nome)
        self.assertEqual(contrato.estado, "assinado")
        self.assertEqual(contrato.efeito_estado, "falhou")

    # ── vermelhos (F5) ──────────────────────────────────────────────
    def test_vencido_sem_usuario_interno_vai_ao_admin(self):
        with self.subTest("termo do site: Usuário Público no criador e no pedido"):
            contrato, pedido = self._contrato(self.publico)
            self.assertEqual(contrato.create_uid, self.publico, "Premissa: termo do site")
            self.assertEqual(pedido.responsavel_id, self.publico, "Premissa: pedido do site")
            self._vencer(pedido)
            self.assertEqual(self._atividade(contrato, "Assinatura vencida").user_id, self.admin,
                             "Sem criador nem responsável internos, a atividade vai ao "
                             "administrador — nunca ao Usuário Público")
        with self.subTest("criador e responsável internos, mas arquivados"):
            contrato, pedido = self._contrato(self.criador)
            pedido.responsavel_id = self.recepcao
            (self.criador | self.recepcao).active = False
            self._vencer(pedido)
            self.assertEqual(self._atividade(contrato, "Assinatura vencida").user_id, self.admin,
                             "Usuário arquivado (quem saiu) não vê a atividade")

    def test_efeito_falhou_vai_a_usuario_interno(self):
        contrato, pedido = self._contrato(self.publico)
        pedido.responsavel_id = self.recepcao
        self._falhar_efeito(contrato, pedido)
        atividade = self._atividade(contrato, "Contrato assinado: efeito pendente")
        self.assertEqual(atividade.user_id, self.recepcao,
                         "Criador não interno: a atividade vai ao responsável do pedido")
        # Reexecutado por quem só tem "Contratos: usuário" (não lê o pedido de assinatura):
        # a escolha do dono não pode estourar acesso e continua no responsável.
        self.assertFalse(self.recepcao.has_group("gz_sign.group_gz_sign_user"),
                         "Premissa: a recepção não lê pedidos de assinatura")
        with mute_logger(*LOGS_ESPERADOS):
            contrato.with_user(self.recepcao).action_reexecutar_efeito()
        atividades = contrato.activity_ids.filtered(
            lambda a: a.summary == "Contrato assinado: efeito pendente")
        self.assertEqual(len(atividades), 2)
        self.assertEqual(atividades.user_id, self.recepcao)

    # ── guardas (verdes também no código antigo) ────────────────────
    def test_criador_interno_continua_recebendo(self):
        contrato, pedido = self._contrato(self.criador)
        pedido.responsavel_id = self.recepcao
        self._vencer(pedido)
        self.assertEqual(self._atividade(contrato, "Assinatura vencida").user_id, self.criador)

    def test_efeito_falhou_com_criador_interno_continua_com_ele(self):
        contrato, pedido = self._contrato(self.criador)
        pedido.responsavel_id = self.recepcao
        self._falhar_efeito(contrato, pedido)
        self.assertEqual(
            self._atividade(contrato, "Contrato assinado: efeito pendente").user_id,
            self.criador)
