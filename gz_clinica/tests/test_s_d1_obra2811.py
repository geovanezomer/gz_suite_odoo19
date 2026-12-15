# -*- coding: utf-8 -*-
"""Obra 2811 "simplificar sem perder", frente D1 (núcleo `gz_clinica`), segunda leva.

* **Taxas zero** (dono, 28/11/2026 01:39): a pós-migração zera taxa de adesão e taxa de inclusão em
  todos os planos (também o arquivado e o que tem associados, que a trava `CAMPOS_CONTRATUAIS` não
  deixa mudar pela tela); o plano novo nasce com 0; com 0, a janela de tirar e a de incluir de novo
  dizem "inclusão sem taxa" (antes: "inclusão com sem taxa de inclusão").
* **F4.1** (ENG-7/PRD-8): "Arquivar quem sai do convênio" no modo desenvolvedor.
* **F4.2** (ODO-5): o aviso mínimo do reajuste é constante da suíte (30 dias); o parâmetro gravado
  fica e é ignorado.
* **F4.3** (ENG-8): as chaves dormentes do núcleo têm data (28/12/2026); passou, o guarda falha.
* **F5.3** (OPS-3): as rotinas de pontos e vouchers (0 registro nas cinco, programa desligado)
  nascem desligadas e a pós-migração as desliga; o que avisa o associado continua ligado.
* **F5.4/F5.5** (UX-5/OPS-5): "Atualizações de contato" no backend; as listas principais explicam
  a lista vazia (marcar as cinco unidades no seletor de empresas).

Vermelhos contra o ramo base `a0d3e60` (s_int): ver o relatório da frente D1. Os marcados "guarda"
passam também no código antigo, de propósito. Rodar: --test-tags gz_s_d1
"""
import importlib.util
from datetime import date, timedelta
from pathlib import Path

from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, marca_do_servidor

MODULO = Path(__file__).resolve().parent.parent
FRASE_SELETOR = "seletor de empresas"


def _migracao(nome):
    """A pós-migração da obra (a pasta ganha o número da versão na integração)."""
    [caminho] = sorted(MODULO.glob("migrations/*/%s" % nome))
    spec = importlib.util.spec_from_file_location("gz_mig_s_d1_" + caminho.stem.replace("-", "_"),
                                                  caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _cpf(nove):
    numeros = [int(c) for c in nove]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(numeros))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    s = "".join(map(str, numeros))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


# ── Taxas zero ───────────────────────────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_d1")
class TestSd1TaxasZero(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False,
                                                 "gz_validar_agenda_profissional": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Plano = cls.env["gz.clinica.plano.comercial"]
        cls.recepcao = new_test_user(
            cls.env, login="s_d1_recepcao", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.env.company.id, company_ids=[cls.env.company.id])
        cls.n = 0

    def _convenio(self, **plano):
        type(self).n += 1
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa s_d1 %02d" % self.n, "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        plano = self.Plano.create(dict({
            "name": "Família s_d1 %02d" % self.n, "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 3, "trocas_periodo_meses": 12,
            "quarentena_reinclusao_dias": 0}, **plano))
        return convenio, plano

    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s s_d1 %02d" % (nome, self.n),
                                 vat=_cpf("8%02d81%04d" % (self.n, self.n)),
                                 phone="4897777%04d" % self.n)

    def _familia(self, convenio):
        titular = self.Vinculo.create({
            "paciente_id": self._pessoa("Titular").id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-S-D1-%02d" % self.n,
            "data_adesao": self.hoje - relativedelta(months=3)})
        titular.gz_registrar_aceite("presencial", "termo de teste s_d1")
        dep = self.Vinculo.create({
            "paciente_id": self._pessoa("Dep").id, "convenio_id": convenio.id,
            "numero_identificacao": titular.numero_identificacao,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id})
        return titular, dep

    def _janela(self, acao):
        return self.env[acao["res_model"]].with_user(self.recepcao).with_context(
            **acao["context"]).create({})

    def test_guarda_plano_novo_nasce_sem_taxas(self):
        _convenio, plano = self._convenio()
        self.assertEqual((plano.taxa_adesao, plano.taxa_inclusao_dependente), (0.0, 0.0))

    def test_migracao_zera_plano_com_associados_e_arquivado(self):
        convenio, plano = self._convenio(taxa_adesao=50.0, taxa_inclusao_dependente=36.0)
        self.Vinculo.with_context(gz_termos_desligados=marca_do_servidor()).create({
            "paciente_id": self._pessoa("Associado").id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-S-D1-MIG"})
        self.assertTrue(plano.vinculo_ids, "cenário: o plano tem associado")
        with self.assertRaisesRegex(UserError, "já tem associados"):
            plano.write({"taxa_inclusao_dependente": 0.0})       # a tela não deixa
        _c, arquivado = self._convenio(taxa_inclusao_dependente=20.0)
        arquivado.active = False
        _c, zerado = self._convenio()
        self.env.flush_all()
        modulo = _migracao("post-taxas_zero.py")
        with self.assertLogs("gz_mig_s_d1_post_taxas_zero", "INFO") as logs:
            modulo.migrate(self.env.cr, "19.0.85.7.0")
        self.assertTrue(any("tinha taxa de adesão 50" in linha and "inclusão de dependente 36"
                            in linha for linha in logs.output), logs.output)
        modulo.migrate(self.env.cr, "19.0.85.7.0")                # idempotente
        modulo.migrate(self.env.cr, None)                         # instalação nova: nada
        (plano | arquivado | zerado).invalidate_recordset()
        for p in plano | arquivado | zerado:
            self.assertEqual((p.taxa_adesao, p.taxa_inclusao_dependente), (0.0, 0.0), p.name)

    def test_sem_taxa_a_janela_diz_inclusao_sem_taxa(self):
        """Com 0 (o padrão de agora), "Tirar do contrato" e "Incluir de novo" dizem "inclusão sem
        taxa" — antes: "inclusão com sem taxa de inclusão"."""
        convenio, _plano = self._convenio()
        _titular, dep = self._familia(convenio)
        saida = self._janela(dep.with_user(self.recepcao).action_gz_tirar_do_contrato())
        self.assertFalse(saida.erro)
        self.assertIn("Para voltar depois: inclusão sem taxa, conta como substituição.",
                      saida.texto)
        self.assertNotIn("com sem taxa", saida.texto)
        dep.with_user(self.recepcao).with_context(gz_motivo="teste").write({"ativo": False})  # Q57: a saída (o efeito do termo)
        volta = self._janela(dep.with_user(self.recepcao).action_gz_incluir_de_novo())
        self.assertFalse(volta.erro)
        self.assertIn("Inclusão sem taxa.", volta.texto)
        self.assertNotIn("com sem taxa", volta.texto)

    def test_guarda_com_taxa_a_frase_continua(self):
        convenio, _plano = self._convenio(taxa_inclusao_dependente=25.0)
        _titular, dep = self._familia(convenio)
        saida = self._janela(dep.with_user(self.recepcao).action_gz_tirar_do_contrato())
        self.assertIn("Para voltar depois: inclusão com taxa de inclusão de R$ 25,00", saida.texto)


# ── F4.1 e F4.2: Definições ──────────────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_d1")
class TestSd1Definicoes(GzClinicaTestCase):

    def _no(self, arch, campo):
        [no] = etree.fromstring(arch).xpath("//field[@name='%s']" % campo)
        return no

    def _escondido(self, no):
        while no is not None:
            if no.get("invisible") in ("1", "True", "true"):
                return True
            no = no.getparent()
        return False

    def test_f41_arquivar_ao_sair_so_no_modo_desenvolvedor(self):
        vista = self.env.ref("base.res_config_settings_view_form")
        arch = self.env["res.config.settings"].get_view(vista.id, "form")["arch"]
        self.assertTrue(self._escondido(self._no(arch, "gz_arquivar_ao_sair")),
                        "fora do modo desenvolvedor, \"Arquivar quem sai\" não aparece")
        # e continua valendo: o campo é da unidade e lê o mesmo valor
        tela = self.env["res.config.settings"].create({})
        self.assertEqual(tela.gz_arquivar_ao_sair, self.env.company.gz_arquivar_ao_sair)

    def test_f42_aviso_minimo_some_ate_do_modo_desenvolvedor(self):
        combinada = self.env.ref("base.res_config_settings_view_form")._get_combined_arch()
        [no] = combinada.xpath("//field[@name='gz_reajuste_aviso_dias']")
        self.assertTrue(self._escondido(no), "constante da suíte não tem opção, nem no avançado")

    def test_f42_aviso_minimo_e_constante_e_o_gravado_e_ignorado(self):
        from ..models import constantes_suite
        from ..models.constantes_suite import REAJUSTE_AVISO_DIAS, constante
        constantes_suite._avisados.clear()
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_clinica.reajuste_aviso_dias", "60")
        self.assertEqual(REAJUSTE_AVISO_DIAS, 30)
        with self.assertLogs("odoo.addons.gz_clinica.models.constantes_suite", "WARNING"):
            self.assertEqual(constante(self.env, "gz_clinica.reajuste_aviso_dias"), 30)
        self.assertEqual(ICP.get_param("gz_clinica.reajuste_aviso_dias"), "60",
                         "o parâmetro gravado fica")
        # o reajuste com 31 dias de aviso é programado (com 60 gravado, era recusado)
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa s_d1 reajuste", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0, "email": "f@coop-s-d1.test"})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano s_d1 reajuste", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01"})
        self.env["gz.clinica.paciente.convenio"].with_context(
            gz_termos_desligados=marca_do_servidor()).create({
                "paciente_id": self._gz_paciente("Titular s_d1 reajuste").id,
                "convenio_id": convenio.id, "numero_identificacao": "UC-S-D1-REAJ"})
        reajuste = self.env["gz.clinica.reajuste"].create({
            "convenio_id": convenio.id, "titular_novo": 39.9, "dependente_novo": 19.9,
            "vigencia": fields.Date.today() + timedelta(days=31)})
        reajuste.action_programar()
        self.assertNotEqual(reajuste.estado, "rascunho")
        # e o assistente de publicar a revisão sugere a vigência com os 30 dias
        vigencia = self.env["gz.clinica.documento.publicar"].default_get(["vigencia"])["vigencia"]
        self.assertEqual(fields.Date.to_date(vigencia),
                         fields.Date.context_today(self.env.user) + timedelta(days=30))
        with self.assertRaisesRegex(UserError, "aviso mínimo é de 30 dias"):
            self.env["gz.clinica.reajuste"].create({
                "convenio_id": convenio.id, "titular_novo": 41.0, "dependente_novo": 20.0,
                "vigencia": fields.Date.today() + timedelta(days=5)}).action_programar()


# ── F4.3: chaves dormentes com data ──────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_d1")
class TestSd1ChavesDormentes(GzClinicaTestCase):

    def test_chaves_dormentes_dentro_do_prazo(self):
        """Guarda com data: passa até 28/12/2026; depois FALHA até o dono decidir."""
        from ..models.chaves_dormentes import CHAVES_DORMENTES, vencidas
        self.assertTrue(CHAVES_DORMENTES)
        atrasadas = vencidas(date.today())
        self.assertFalse(atrasadas, "decida: ligar ou remover o ramo — %s" % "; ".join(
            "%s (%s; prazo %s)" % (chave, o_que, prazo.strftime("%d/%m/%Y"))
            for chave, (_onde, o_que, prazo) in sorted(atrasadas.items())))

    def test_o_guarda_falha_depois_da_data(self):
        from ..models.chaves_dormentes import CHAVES_DORMENTES, DECIDIR_ATE, vencidas
        self.assertEqual(DECIDIR_ATE, date(2026, 12, 28))
        self.assertFalse(vencidas(DECIDIR_ATE))
        self.assertEqual(set(vencidas(DECIDIR_ATE + timedelta(days=1))), set(CHAVES_DORMENTES))

    def test_as_chaves_existem_e_nascem_desligadas(self):
        """A lista acompanha o código: cada chave existe, nasce desligada, e o arquivo citado a lê."""
        from ..models.chaves_dormentes import CHAVES_DORMENTES
        from ..models.identidade_associado import PARAM_EXIGE_TERMO
        self.assertIn(PARAM_EXIGE_TERMO, CHAVES_DORMENTES)
        # Obra 0512 (Q49): a D4a foi DECIDIDA (o ramo saiu) — não volta à lista nem ao modelo
        self.assertNotIn("res.company.gz_saida_dependente_pelo_proprio", CHAVES_DORMENTES)
        self.assertNotIn("gz_saida_dependente_pelo_proprio", self.env["res.company"]._fields)
        self.assertNotIn("gz_saida_dependente_pelo_proprio",
                         self.env["res.config.settings"]._fields)
        self.assertFalse(self.env["res.config.settings"]._fields["gz_identidade_exige_termo"]
                         .default)
        for chave, (onde, _o_que, _prazo) in CHAVES_DORMENTES.items():
            nome = chave.split(".")[-1]
            texto = (MODULO.parent / onde).read_text(encoding="utf-8")
            self.assertTrue(nome in texto or chave in texto, "%s não está em %s" % (chave, onde))


# ── F5.3: rotinas de modelos sem uso ─────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_d1")
class TestSd1Crons(GzClinicaTestCase):

    def test_pontos_e_vouchers_nascem_desligados(self):
        """Base nova: o XML já nasce desligado (a base que já tem as rotinas é `noupdate` — quem as
        desliga é a pós-migração, testada abaixo)."""
        arvore = etree.parse(str(MODULO / "data" / "referral_data.xml"))
        for nome in ("cron_gz_expirar_pontos", "cron_gz_expirar_vouchers"):
            [ativo] = arvore.xpath("//record[@id='%s']/field[@name='active']" % nome)
            self.assertEqual(ativo.get("eval"), "False", nome)

    def test_migracao_desliga_so_sem_registro_e_e_idempotente(self):
        pontos = self.env.ref("gz_clinica.cron_gz_expirar_pontos")
        vouchers = self.env.ref("gz_clinica.cron_gz_expirar_vouchers")
        (pontos | vouchers).write({"active": True})
        self.env.flush_all()
        modulo = _migracao("post-crons_sem_uso.py")
        self.env.cr.execute("SELECT 1 FROM gz_clinica_ponto_movimento LIMIT 1")
        com_pontos = bool(self.env.cr.fetchone())
        self.env.cr.execute("SELECT 1 FROM gz_clinica_resgate LIMIT 1")
        com_vouchers = bool(self.env.cr.fetchone())
        desligadas = modulo.desligar(self.env.cr)
        self.assertEqual(set(desligadas), {n for n, tem in (
            ("cron_gz_expirar_pontos", com_pontos), ("cron_gz_expirar_vouchers", com_vouchers))
            if not tem})
        self.assertEqual(modulo.desligar(self.env.cr), [], "idempotente")
        (pontos | vouchers).invalidate_recordset(["active"])
        self.assertEqual(pontos.active, com_pontos)
        self.assertEqual(vouchers.active, com_vouchers)

    def test_migracao_nao_desliga_quando_o_modelo_tem_registro(self):
        vouchers = self.env.ref("gz_clinica.cron_gz_expirar_vouchers")
        vouchers.active = True
        recompensa = self.env["gz.clinica.recompensa"].create({
            "name": "Recompensa s_d1", "pontos": 10})
        self.env["gz.clinica.resgate"].sudo().create({
            "paciente_id": self._gz_paciente("Paciente s_d1 voucher").id,
            "recompensa_id": recompensa.id, "pontos": 10})
        self.env.flush_all()
        self.assertNotIn("cron_gz_expirar_vouchers", _migracao("post-crons_sem_uso.py").desligar(
            self.env.cr))
        vouchers.invalidate_recordset(["active"])
        self.assertTrue(vouchers.active)

    def test_guarda_o_que_avisa_o_associado_continua_ligado(self):
        for xmlid in ("gz_clinica.cron_gz_comunicados", "gz_clinica.cron_gz_reajustes",
                      "gz_clinica.cron_gz_falecimento_sem_confirmacao",
                      "gz_clinica.cron_gz_contato_troca_expurgo",
                      "gz_clinica.cron_gz_consentimento_expirar"):
            self.assertTrue(self.env.ref(xmlid).active, xmlid)


# ── F5.4 e F5.5: glossário e "lista vazia" no backend ────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_d1")
class TestSd1GlossarioEListaVazia(GzClinicaTestCase):

    #: as listas principais do gz_clinica com regra por empresa
    ACOES = ("action_uc", "action_gz_transferencia", "action_gz_contato_troca",
             "action_lista_espera", "action_pre_autorizacao", "action_solicitacao",
             "action_contatos_fazer", "action_fila_atendimento", "action_lista_atendimentos_medico",
             "action_lista_atendimentos_odonto", "action_gz_para_o_gestor")

    def test_lista_vazia_explica_o_seletor_de_empresas(self):
        sem = [a for a in self.ACOES
               if FRASE_SELETOR not in (self.env.ref("gz_clinica.%s" % a).help or "")]
        self.assertFalse(sem, "sem a dica do seletor de empresas: %s" % sem)

    def test_atualizacoes_de_contato_no_backend(self):
        """O balcão diz "Atualizar contato"; "troca" fica para "Pôr outra pessoa no lugar"."""
        menu = self.env.ref("gz_clinica.menu_gz_contato_troca")
        acao = self.env.ref("gz_clinica.action_gz_contato_troca")
        self.assertEqual((menu.name, acao.name), ("Atualizações de contato",) * 2)
        self.assertEqual(self.env["res.partner"]._fields["gz_contato_troca_ids"].string,
                         "Atualizações de contato")
        menus = self.env["ir.ui.menu"].search([]).filtered(
            lambda m: m.get_external_id().get(m.id, "").startswith("gz_clinica."))
        self.assertFalse(menus.filtered(lambda m: "troca de contato" in (m.name or "").lower()
                                        or "trocas de contato" in (m.name or "").lower()))
