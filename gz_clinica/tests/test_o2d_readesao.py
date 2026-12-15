# -*- coding: utf-8 -*-
"""Onda 2 do ciclo do contrato, tarefa O2D (24/11/2026): C8 + D5 + C13 no núcleo.

* **C8** — a readesão tem um formato só (linha nova, D6) e o histórico diz "Readesão" sempre que a
  pessoa já teve contrato ENCERRADO neste convênio — o "Contrato novo" no backend gravava "adesão"
  sem rótulo.
* **D5** (dono, 24/11 19:09: não bloqueia) — a readesão com multa de contrato anterior em aberto
  (fatura da multa sem baixa) CONCLUI; a multa vai à fila "a conferir" do gestor (estado no
  contrato novo + tarefa), que registra quitada, parcelada ou perdoada (motivo obrigatório; só
  gestor ou administrador), com evento no histórico do contrato encerrado.
* **C13** — a prévia (`gz_previa_entrada`) confere a quarentena pela MESMA conta da aprovação
  (`_gz_quarentena`): a família não assina o que a aprovação recusaria.

Vermelhos contra o main 64d70ca: test_contrato_novo_no_backend_rotula_readesao,
test_readesao_com_multa_conclui_e_vai_ao_gestor, test_gestor_resolve_sem_efeito_no_contrato_novo,
test_so_gestor_resolve_e_com_motivo, test_previa_confere_a_quarentena,
test_previa_e_aprovacao_dizem_o_mesmo. Guardas: a fatura cancelada ou paga não trava; a adesão
de quem nunca teve contrato segue sem rótulo de readesão.
Rodar: --test-tags gz_o2d
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase
from .test_portal_agendar import _cpf



@tagged("post_install", "-at_install", "gz_o2d")
class TestO2dReadesao(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.unidade = cls.env["res.company"].create({
            "name": "Unidade Readesão (o2d)",
            "currency_id": cls.env.company.currency_id.id,
            "country_id": cls.env.company.country_id.id})
        cls.env.user.company_ids |= cls.unidade
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=cls.unidade, install_demo=False)
        cls.produto = cls.env["product.product"].create({
            "name": "Taxas do contrato (o2d)", "type": "service", "list_price": 0.0})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa Readesão (o2d)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": cls.unidade.id})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (o2d)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0,
            "cobrar_taxas_em": "recepcao", "produto_taxa_id": cls.produto.id,
            "dependentes_max": 5, "trocas_max": 5, "trocas_periodo_meses": 12,
            "quarentena_reinclusao_dias": 60})
        grupos = "base.group_user,base.group_partner_manager"
        cls.recepcao = new_test_user(cls.env, login="o2d_recepcao",
                                     groups=grupos + ",gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="o2d_gestor",
                                   groups=grupos + ",gz_clinica.group_gestor")
        cls.n = 0

    # ── fixtures (família COM CPF) ─────────────────────────────────────────
    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s o2d %02d" % (nome, self.n), vat=_cpf(732600000 + self.n),
                                 phone="4899988%04d" % self.n,
                                 gz_nome_mae="Mãe Readesão Lima", gz_nome_pai="Pai Readesão Lima")

    def _titular(self, meses=3):
        pessoa = self._pessoa("Titular")
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O2D-%02d" % self.n,
            "data_adesao": self.hoje - relativedelta(months=meses)})
        # a multa só vale para quem aceitou o contrato (`aceite_contrato.gz_calcular_multa`)
        vinculo.gz_registrar_aceite("presencial", "Termo impresso e assinado (o2d)")
        return vinculo

    def _cancelado_com_multa(self):
        """Fora dos 7 dias, plano com multa e produto: o cancelamento lança a fatura da multa (em
        rascunho, como `_gz_faturar` faz) — a multa em aberto."""
        vinculo = self._titular()
        vinculo.gz_cancelar_contrato("Mudou de cidade (o2d)")
        multa = vinculo.evento_ids.filtered(lambda e: e.tipo == "multa")
        self.assertTrue(multa.fatura_id, "premissa: a multa tem fatura")
        return vinculo, multa

    def _contrato_novo(self, antigo, usuario=None):
        """O "Contrato novo" no backend: linha NOVA de titular para a mesma pessoa (D6)."""
        Vinculo = self.Vinculo.with_user(usuario) if usuario else self.Vinculo
        return Vinculo.create({
            "paciente_id": antigo.paciente_id.id, "convenio_id": self.convenio.id,
            "numero_identificacao": antigo.numero_identificacao})

    def _adesao(self, vinculo):
        return vinculo.evento_ids.filtered(lambda e: e.tipo == "adesao")

    # ── C8: o rótulo ───────────────────────────────────────────────────────
    def test_contrato_novo_no_backend_rotula_readesao(self):
        antigo, multa = self._cancelado_com_multa()
        multa.fatura_id.button_cancel()          # sem multa em aberto: só o rótulo em jogo
        novo = self._contrato_novo(antigo, self.recepcao)
        self.assertNotEqual(novo, antigo)
        self.assertEqual(self._adesao(novo).mapped("motivo"), ["Readesão"],
                         "quem já teve contrato encerrado neste convênio volta por READESÃO")

    def test_adesao_de_quem_nunca_teve_contrato_nao_e_readesao(self):
        vinculo = self._titular(meses=0)
        self.assertEqual(self._adesao(vinculo).mapped("motivo"), [False])
        self.assertFalse(vinculo._gz_e_readesao())

    # ── D5: multa em aberto ────────────────────────────────────────────────
    def _tarefas(self, pessoa):
        return pessoa.sudo().activity_ids.filtered(
            lambda a: "Conferir a multa do contrato anterior" in (a.summary or ""))

    def test_readesao_com_multa_conclui_e_vai_ao_gestor(self):
        """D5 (dono, 24/11 19:09): não bloqueia. A readesão conclui na hora, e a multa anterior em
        aberto vai à fila "a conferir" do gestor (estado no contrato novo + tarefa)."""
        antigo, multa = self._cancelado_com_multa()
        pendencias = self.Vinculo.gz_multas_em_aberto(antigo.paciente_id, self.convenio)
        self.assertEqual([p["fatura"] for p in pendencias], [multa.fatura_id])
        novo = self._contrato_novo(antigo, self.recepcao)
        self.assertTrue(novo.ativo, "a readesão concluiu")
        self.assertEqual(self._adesao(novo).mapped("motivo"), ["Readesão"])
        self.assertEqual(novo.gz_multa_anterior_estado, "a_conferir")
        texto = novo.gz_multa_anterior_texto
        self.assertIn("o gestor da unidade vai tratar", texto)
        for palavra in ("recusad", "não pode", "impedid", "negad", "quarentena"):
            self.assertNotIn(palavra, texto.lower(), "só informa: não condiciona a entrada")
        tarefas = self._tarefas(antigo.paciente_id)
        self.assertTrue(tarefas, "a tarefa do gestor")
        self.assertTrue(all(t.user_id.has_group("gz_clinica.group_gestor")
                            or t.user_id.has_group("base.group_system") for t in tarefas))

    def test_gestor_resolve_sem_efeito_no_contrato_novo(self):
        for resolucao in ("quitada", "parcelada", "perdoada"):
            with self.subTest(resolucao=resolucao), self.env.cr.savepoint():
                antigo, _multa = self._cancelado_com_multa()
                novo = self._contrato_novo(antigo, self.recepcao)
                antes = (novo.ativo, novo.data_adesao, novo.plano_id, novo.data_inicio_contrato)
                eventos = self.Vinculo.with_user(self.gestor).gz_resolver_multa_em_aberto(
                    antigo.paciente_id, self.convenio, resolucao, "Acordo com a direção (o2d)")
                self.assertEqual(eventos.vinculo_id, antigo, "no histórico do contrato encerrado")
                self.assertEqual((eventos.tipo, eventos.gz_multa_resolucao, eventos.usuario_id),
                                 ("multa_resolvida", resolucao, self.gestor))
                self.assertIn("Acordo com a direção (o2d)", eventos.motivo)
                self.assertFalse(self.Vinculo.gz_multas_em_aberto(antigo.paciente_id,
                                                                  self.convenio))
                novo.invalidate_recordset()
                self.assertEqual(novo.gz_multa_anterior_estado, resolucao)
                self.assertEqual(
                    (novo.ativo, novo.data_adesao, novo.plano_id, novo.data_inicio_contrato),
                    antes, "sem efeito sobre o contrato novo")
                self.assertFalse(self._tarefas(antigo.paciente_id), "a tarefa se encerra")
                with self.assertRaises(UserError):
                    eventos.write({"motivo": "outro"})       # histórico imutável

    def test_so_gestor_resolve_e_com_motivo(self):
        antigo, _multa = self._cancelado_com_multa()
        with self.assertRaises(AccessError):
            self.Vinculo.with_user(self.recepcao).gz_resolver_multa_em_aberto(
                antigo.paciente_id, self.convenio, "perdoada", "Pediu (o2d)")
        with self.assertRaisesRegex(UserError, "motivo"):
            self.Vinculo.with_user(self.gestor).gz_resolver_multa_em_aberto(
                antigo.paciente_id, self.convenio, "perdoada", "   ")
        with self.assertRaises(AccessError):
            antigo.with_user(self.recepcao).action_gz_multa_em_aberto()
        acao = antigo.with_user(self.gestor).action_gz_multa_em_aberto()
        assistente = self.env[acao["res_model"]].with_user(self.gestor).with_context(
            acao["context"]).create({"resolucao": "quitada", "motivo": "Pagou no caixa (o2d)"})
        self.assertIn("R$ 150,00", assistente.em_aberto)
        assistente.action_confirmar()
        self.assertFalse(self.Vinculo.gz_multas_em_aberto(antigo.paciente_id, self.convenio))

    def test_fatura_paga_nao_trava(self):
        antigo, multa = self._cancelado_com_multa()
        fatura = multa.fatura_id.with_company(self.unidade)
        fatura.action_post()
        self.assertTrue(self.Vinculo.gz_multas_em_aberto(antigo.paciente_id, self.convenio),
                        "lançada e não paga: em aberto")
        self.env["account.payment.register"].with_company(self.unidade).with_context(
            active_model="account.move", active_ids=fatura.ids).create({})._create_payments()
        self.assertIn(fatura.payment_state, ("paid", "in_payment"))
        self.assertFalse(self.Vinculo.gz_multas_em_aberto(antigo.paciente_id, self.convenio))
        novo = self._contrato_novo(antigo, self.recepcao)
        self.assertEqual(self._adesao(novo).mapped("motivo"), ["Readesão"])

    def test_religar_pela_lista_continua_recusado(self):
        """D6 continua: a multa não abre outro caminho de volta."""
        antigo, _multa = self._cancelado_com_multa()
        with self.assertRaisesRegex(UserError, "Contrato novo"):
            antigo.with_user(self.recepcao).write({"ativo": True})

    # ── C13: a prévia confere a quarentena ─────────────────────────────────
    def _familia_com_saida(self):
        titular = self._titular()
        dependente = self._pessoa("Dependente")
        dep = self.Vinculo.create({
            "paciente_id": dependente.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": titular.numero_identificacao})
        dep.write({"ativo": False})
        return titular, dep

    def test_previa_confere_a_quarentena(self):
        titular, dep = self._familia_com_saida()
        previa = titular.gz_previa_entrada(entram=1, pessoas=dep.paciente_id)
        self.assertIn("só pode voltar a partir de", previa["erro"])
        self.assertIn(dep.paciente_id.name, previa["erro"])
        # sem a pessoa (alguém novo), a prévia segue como antes
        self.assertEqual(titular.gz_previa_entrada(entram=1)["erro"], "")
        outra = self._pessoa("Outra Pessoa")
        self.assertEqual(titular.gz_previa_entrada(entram=1, pessoas=outra)["erro"], "")

    def test_previa_e_aprovacao_dizem_o_mesmo(self):
        """O ponto único: a recusa da prévia é a mesma frase que a aprovação levanta."""
        titular, dep = self._familia_com_saida()
        previa = titular.gz_previa_entrada(entram=1, pessoas=dep.paciente_id)["erro"]
        with self.assertRaises(UserError) as recusa, self.env.cr.savepoint():
            dep.write({"ativo": True})
        self.assertEqual(str(recusa.exception.args[0]), previa)
