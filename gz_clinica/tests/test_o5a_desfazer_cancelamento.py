# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 5, tarefa O5A — "Desfazer cancelamento" (D6, C15).

O cancelamento feito por ENGANO volta pela MESMA adesão, só pelo administrador (`base.group_system`;
o gestor não), com motivo e a janela "o que vai acontecer" calculada no servidor:

* o titular e os dependentes que a CASCATA daquele cancelamento desligou voltam — não quem saiu
  antes por outro motivo —, sem inclusão, sem troca, sem taxa, com as mesmas datas;
* a multa é estornada (rascunho → cancelada; lançada → nota de crédito) e o evento dela anulado;
* o cancelamento e as exclusões da cascata ficam ANULADOS (nada se apaga), com o evento novo
  "cancelamento desfeito" e o motivo;
* as consultas que viraram "particular" voltam ao convênio;
* só até 30 dias, com a UC livre e ninguém noutra família — senão, "Contrato novo".

Vermelho contra o `o2_integra` (8360428): não existe `gz_desfazer_cancelamento` (nem a janela, o
botão e os eventos); o titular cancelado não volta por caminho nenhum.

Rodar: --test-tags gz_o5a
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models.gz_marcas import MARCA

from .comum import GzClinicaTestCase


def _cpf(numero):
    """CPF válido (fictício) a partir de 9 dígitos — a família dos testes tem CPF."""
    digitos = [int(c) for c in "%09d" % (numero % 10 ** 9)]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


class _FamiliaO5a(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa O5A", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.produto = cls.env["product.product"].create({
            "name": "Taxas do contrato (O5A)", "type": "service", "list_price": 0.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família O5A com multa", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0, "dependentes_max": 5,
            "produto_taxa_id": cls.produto.id, "cobrar_taxas_em": "recepcao",
            "taxa_inclusao_dependente": 20.0, "taxa_adesao": 30.0,
            "trocas_max": 10, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        grupos = "base.group_user,gz_clinica.group_gestor,base.group_partner_manager"
        cls.gestor = new_test_user(cls.env, login="o5a_gestor", groups=grupos)
        cls.recepcao = new_test_user(cls.env, login="o5a_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.admin = new_test_user(cls.env, login="o5a_admin",
                                  groups=grupos + ",base.group_system")
        cls.medico = cls._gz_profissional()
        cls.n = 0
        cls.horas = 0

    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s O5A %02d" % (nome, self.n), vat=_cpf(452290000 + self.n))

    def _titular(self, dias_de_adesao=90):
        type(self).n += 1
        pessoa = self._gz_paciente("Titular O5A %02d" % self.n, vat=_cpf(452300000 + self.n))
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "777.%03d-%d" % (self.n, self.n % 10),
            "data_adesao": self.hoje - relativedelta(days=dias_de_adesao)})
        vinculo.gz_registrar_aceite("presencial", "termo de teste O5A")
        return vinculo

    def _dependente(self, v_tit, pessoa=None):
        pessoa = pessoa or self._pessoa("Dependente")
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": v_tit.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": v_tit.paciente_id.id,
            "numero_identificacao": v_tit.numero_identificacao})

    def _consulta(self, paciente, dias=5):
        type(self).horas += 1
        return self.Consulta.create({
            "paciente_id": paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.now() + relativedelta(days=dias, hours=self.horas)})

    def _eventos(self, vinculo, tipo):
        return self.Evento.search([("vinculo_id", "=", vinculo.id), ("tipo", "=", tipo)])

    def _desfazer(self, vinculo, motivo="Cancelado no titular errado (homônimo)"):
        return vinculo.with_user(self.admin).gz_desfazer_cancelamento(motivo)


@tagged("post_install", "-at_install", "gz_o5a", "gz_o5a_volta")
class TestO5aDesfazerVolta(_FamiliaO5a):
    """Quem volta, como volta e o que fica no histórico."""

    def test_titular_e_cascata_voltam_na_mesma_adesao(self):
        v_tit = self._titular()
        ana, bia = self._dependente(v_tit), self._dependente(v_tit)
        saiu_antes = self._dependente(v_tit)
        saiu_antes.with_context(gz_motivo="Casou").write({"ativo": False})
        adesao, inicio = v_tit.data_adesao, v_tit.data_inicio_contrato
        adesao_ana = ana.data_adesao
        eventos_antes = {tipo: len(self.Evento.search([
            ("vinculo_id", "in", (v_tit | ana | bia).ids), ("tipo", "=", tipo)]))
            for tipo in ("adesao", "inclusao")}
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.assertFalse(v_tit.ativo or ana.ativo or bia.ativo, "o cenário: a cascata")

        self._desfazer(v_tit)
        self.assertTrue(v_tit.ativo, "o titular volta")
        self.assertTrue(ana.ativo and bia.ativo, "os dependentes da cascata voltam")
        self.assertFalse(saiu_antes.ativo, "quem saiu ANTES, por outro motivo, não volta")
        self.assertEqual((v_tit.data_adesao, v_tit.data_inicio_contrato), (adesao, inicio),
                         "a MESMA adesão: as datas não mudam")
        self.assertEqual(ana.data_adesao, adesao_ana)
        for tipo, quantos in eventos_antes.items():
            self.assertEqual(len(self.Evento.search([
                ("vinculo_id", "in", (v_tit | ana | bia).ids), ("tipo", "=", tipo)])), quantos,
                "não conta como %s (sem taxa, sem troca, sem prazo recomeçando)" % tipo)
        self.assertFalse(self.Evento.search([("vinculo_id", "in", (ana | bia).ids),
                                             ("eh_troca", "=", True)]))
        # nada se apaga: o cancelamento e as exclusões da cascata ficam ANULADOS
        cancelamento = self._eventos(v_tit, "cancelamento")
        self.assertEqual(len(cancelamento), 1)
        desfeito = self._eventos(v_tit, "cancelamento_desfeito")
        self.assertEqual(desfeito.evento_anulado_id, cancelamento)
        self.assertEqual(cancelamento.anulacao_ids, desfeito)
        self.assertIn("Cancelado no titular errado", desfeito.motivo)
        self.assertEqual(desfeito.usuario_id, self.admin)
        for dep in ana | bia:
            exclusao = self._eventos(dep, "exclusao")
            self.assertEqual(len(exclusao), 1)
            self.assertTrue(exclusao.anulacao_ids, "a exclusão da cascata fica anulada")
            self.assertEqual(exclusao.anulacao_ids.tipo, "exclusao_anulada")
        self.assertFalse(self._eventos(saiu_antes, "exclusao").anulacao_ids,
                         "a saída anterior continua valendo")
        self.assertIn("desfeito", " ".join(v_tit.paciente_id.message_ids.mapped("body")))

    def test_multa_em_rascunho_e_cancelada_e_o_evento_anulado(self):
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        multa = self._eventos(v_tit, "multa")
        self.assertEqual(multa.valor, 150.0, "o cenário: multa com fatura")
        fatura = multa.fatura_id
        self.assertEqual(fatura.state, "draft")
        self._desfazer(v_tit)
        self.assertEqual(fatura.state, "cancel", "a fatura em rascunho é cancelada")
        estornada = self._eventos(v_tit, "multa_estornada")
        self.assertEqual(estornada.evento_anulado_id, multa)
        self.assertEqual(multa.anulacao_ids, estornada)
        self.assertEqual(estornada.valor, 150.0)

    def test_multa_lancada_recebe_nota_de_credito(self):
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        fatura = self._eventos(v_tit, "multa").fatura_id
        fatura.action_post()
        total = fatura.amount_total
        self.assertEqual(fatura.amount_residual, total)
        self._desfazer(v_tit)
        estorno = self.env["account.move"].search([("reversed_entry_id", "=", fatura.id)])
        self.assertEqual(len(estorno), 1, "a nota de crédito pelo assistente de estorno")
        self.assertEqual(estorno.move_type, "out_refund")
        self.assertEqual(estorno.state, "posted")
        self.assertEqual(estorno.amount_total, total)
        self.assertEqual(fatura.state, "posted", "nada se apaga: a fatura fica, estornada")
        self.assertEqual(fatura.amount_residual, 0.0, "conciliada com o estorno")
        self.assertEqual(self._eventos(v_tit, "multa_estornada").fatura_id, estorno)

    def test_consultas_que_viraram_particular_voltam_ao_convenio(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        c_tit, c_dep = self._consulta(v_tit.paciente_id), self._consulta(dep.paciente_id)
        self.assertEqual(c_dep.convenio_id, self.convenio, "o cenário: marcada pelo convênio")
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.assertFalse(c_tit.convenio_id or c_dep.convenio_id, "o cenário: particular")
        self._desfazer(v_tit)
        self.assertEqual(c_tit.convenio_id, self.convenio)
        self.assertEqual(c_dep.convenio_id, self.convenio)
        self.assertEqual(c_dep.estado, "agendada")

    def test_cancelamento_pela_lista_tambem_se_desfaz(self):
        """O caminho do `write` (RPC/remessa) também registra a cascata."""
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        v_tit.with_context(gz_motivo="Pela remessa").write({"ativo": False})
        self.assertFalse(dep.ativo)
        self._desfazer(v_tit)
        self.assertTrue(v_tit.ativo and dep.ativo)

    def test_cancelamento_antigo_sem_registro_acha_a_cascata(self):
        """Cancelado antes do registro existir: a cascata é a da MESMA transação."""
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        v_tit.sudo().with_context(gz_cancelamento_cascata=MARCA).write(
            {"gz_cancelamento_cascata": None})
        self.assertFalse(v_tit.gz_cancelamento_cascata)
        self._desfazer(v_tit)
        self.assertTrue(dep.ativo)

    def test_depois_de_desfeito_cancela_de_novo_normalmente(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        v_tit.gz_cancelar_contrato("Engano")
        self._desfazer(v_tit)
        v_tit.gz_cancelar_contrato("Agora sim, mudou de cidade")
        self.assertFalse(v_tit.ativo or dep.ativo)
        self.assertEqual(len(self._eventos(v_tit, "cancelamento")), 2)
        self._desfazer(v_tit, "De novo engano")
        self.assertTrue(v_tit.ativo and dep.ativo)
        self.assertEqual(len(self._eventos(dep, "exclusao_anulada")), 2)


@tagged("post_install", "-at_install", "gz_o5a", "gz_o5a_recusa")
class TestO5aDesfazerRecusa(_FamiliaO5a):
    """Quem pode, o motivo, o prazo e quando o caminho é "Contrato novo"."""

    def test_so_o_administrador(self):
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        for usuario in (self.gestor, self.recepcao):
            with self.subTest(usuario=usuario.login):
                with self.assertRaises(AccessError):
                    v_tit.with_user(usuario).gz_desfazer_cancelamento("Engano")
                with self.assertRaises(AccessError):
                    v_tit.with_user(usuario).action_gz_desfazer_cancelamento()
                with self.assertRaises(AccessError):
                    v_tit.with_user(usuario).sudo().gz_desfazer_cancelamento("Engano")
        self.assertFalse(v_tit.ativo)

    def test_motivo_obrigatorio(self):
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        with self.assertRaises(UserError):
            self._desfazer(v_tit, "   ")
        self.assertFalse(v_tit.ativo)

    def test_religar_pela_lista_continua_barrado(self):
        """D6: a lista/RPC não religa; nem a marca de sistema vinda do cliente."""
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        for usuario in (self.gestor, self.admin):
            with self.subTest(usuario=usuario.login), self.assertRaises(UserError):
                v_tit.with_user(usuario).with_context(gz_transferencia=True).write(
                    {"ativo": True})
        self.assertFalse(v_tit.ativo)

    def test_registro_da_cascata_so_do_sistema(self):
        v_tit = self._titular()
        intruso = self._dependente(self._titular())
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        for registro in (v_tit.with_user(self.admin),
                         v_tit.sudo().with_context(gz_cancelamento_cascata=True)):
            with self.assertRaises(UserError):
                registro.write({"gz_cancelamento_cascata": {"dependentes": [intruso.id]}})

    def test_passou_do_prazo(self):
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        cancelamento = self._eventos(v_tit, "cancelamento")
        cancelamento.sudo().with_context(gz_evento_sistema=MARCA).write(
            {"data": fields.Datetime.now() - relativedelta(days=31)})
        self.assertLessEqual(cancelamento.data.date(), self.hoje - relativedelta(days=30),
                             "o cenário: o cancelamento foi há 31 dias")
        self.assertEqual(v_tit._gz_cancelamento_vigente(), cancelamento)
        self.assertTrue(v_tit.with_user(self.admin)._gz_desfazer_dados()["erro"])
        with self.assertRaises(UserError) as erro:
            self._desfazer(v_tit)
        self.assertIn("Contrato novo", str(erro.exception))
        self.assertFalse(v_tit.ativo)

    def test_uc_ocupada_por_outro_titular(self):
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.Vinculo.create({
            "paciente_id": self._pessoa("Inquilino").id, "convenio_id": self.convenio.id,
            "numero_identificacao": v_tit.numero_identificacao})
        with self.assertRaises(UserError) as erro:
            self._desfazer(v_tit)
        self.assertIn("UC", str(erro.exception))
        self.assertIn("Contrato novo", str(erro.exception))
        self.assertFalse(v_tit.ativo)

    def test_dependente_que_entrou_noutra_familia(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self._dependente(self._titular(), pessoa=dep.paciente_id)
        with self.assertRaises(UserError) as erro:
            self._desfazer(v_tit)
        self.assertIn(dep.paciente_id.name, str(erro.exception))
        self.assertIn("Contrato novo", str(erro.exception))
        self.assertFalse(v_tit.ativo)
        self.assertFalse(dep.ativo)

    def test_titular_ja_fez_contrato_novo(self):
        v_tit = self._titular()
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.Vinculo.create({
            "paciente_id": v_tit.paciente_id.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "888.000-1"})
        with self.assertRaises(UserError):
            self._desfazer(v_tit)

    def test_contrato_ativo_ou_dependente_nao_se_desfaz(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        for vinculo in (v_tit, dep):
            with self.subTest(vinculo=vinculo.tipo_titularidade), \
                    self.assertRaises(UserError):
                self._desfazer(vinculo)


@tagged("post_install", "-at_install", "gz_o5a", "gz_o5a_janela")
class TestO5aDesfazerJanela(_FamiliaO5a):
    """A janela "o que vai acontecer" (texto do servidor, Sim/Não) e o botão na lista."""

    def test_texto_do_que_vai_acontecer(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        self._consulta(dep.paciente_id)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        assistente = self.env["gz.clinica.vinculo.desfazer.cancelamento.wizard"].with_user(
            self.admin).create({"vinculo_id": v_tit.id})
        self.assertFalse(assistente.erro)
        texto = assistente.texto
        self.assertIn("a MESMA adesão", texto)
        self.assertIn(dep.paciente_id.name, texto)
        self.assertIn("multa de R$ 150,00 é estornada", texto)
        self.assertIn("1 consulta(s) marcada(s) que tinham virado particular", texto)
        self.assertTrue(v_tit.gz_cancelamento_cascata, "nada foi gravado pela janela")
        self.assertFalse(v_tit.ativo, "abrir a janela (e o 'Não') não grava nada")
        assistente.motivo = "Homônimo"
        assistente.action_sim()
        self.assertTrue(v_tit.ativo and dep.ativo)

    def test_janela_mostra_a_recusa_sem_o_sim(self):
        v_tit = self._titular()
        assistente = self.env["gz.clinica.vinculo.desfazer.cancelamento.wizard"].with_user(
            self.admin).create({"vinculo_id": v_tit.id})
        self.assertIn("não está cancelado", assistente.erro)
        self.assertFalse(assistente.texto)

    def test_o_que_nao_volta_sozinho(self):
        v_tit = self._titular()
        pend = self.Vinculo.sudo().create({
            "paciente_id": self._pessoa("Pendente").id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": v_tit.paciente_id.id,
            "numero_identificacao": v_tit.numero_identificacao,
            "ativo": False, "aguardando_aprovacao": True})
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        previa = v_tit.with_user(self.admin).gz_previa_desfazer_cancelamento()
        self.assertIn("NÃO voltam sozinhos", " ".join(previa["linhas"]))
        self.assertIn(pend.paciente_id.name, " ".join(previa["linhas"]))
        self._desfazer(v_tit)
        self.assertFalse(pend.ativo or pend.aguardando_aprovacao,
                         "a inclusão encerrada não volta sozinha")

    def test_botao_so_para_o_administrador(self):
        vista = self.env.ref("base.view_partner_form").id
        com = self.env["res.partner"].with_user(self.admin).get_view(vista, "form")["arch"]
        sem = self.env["res.partner"].with_user(self.gestor).get_view(vista, "form")["arch"]
        self.assertIn("action_gz_desfazer_cancelamento", com)
        self.assertNotIn("action_gz_desfazer_cancelamento", sem)
