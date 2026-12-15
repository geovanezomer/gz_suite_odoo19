# -*- coding: utf-8 -*-
"""Obra 2811 "simplificar sem perder", frente A (núcleo `gz_clinica`).

* **F2.1** (ENG-3/ODO-1): toda tarefa do gestor no ciclo do contrato é do tipo da caixa "Para o
  gestor" (`gz_clinica.mail_activity_type_gestao_contratos`) — transferência (o pedido e o aviso da
  cooperativa), troca de cooperativa, multa antiga, falecimento (a confirmar e não confirmado),
  família do falecido, aditivo, dependente de mais de um titular, UC com mais de um titular. A
  pós-migração troca o tipo das ABERTAS desses assuntos.
* **F2.2** (ENG-4): uma regra só de quem recebe (`res.company._gz_contato_responsaveis`): nunca
  usuário inativo ou de portal; os dois avisos de legado deixam o `base.user_admin` fixo.
* **F3.1** (ENG-1/ODO-3/PRD-2): o aceite por código do vínculo está congelado (o servidor recusa) e
  o assistente fica só com o termo em papel; o caminho com uso (`gz_registrar_aceite`) não muda.
* **F3.2** (ENG-6/ODO-4/PRD-3, ENG-B3, PRD-B1): sem quarentena no plano, "Reincluir sem quarentena"
  some do assistente e o servidor recusa (cobrava a taxa e recomeçava o prazo); "Desfazer a saída"
  é o caminho e não cobra.

Vermelhos contra o ramo base `168f507` (s_base): os tipos eram "To-Do", os legados iam ao
administrador, o inativo entrava com `active_test=False`, o código era enviado, o assistente
mostrava "Enviar código", "Reincluir" sem quarentena era aceito e cobrava a taxa, e a migração não
existia. Rodar: --test-tags gz_s_a
"""
import base64
import importlib.util
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from lxml import etree

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase

TIPO_GESTOR = "gz_clinica.mail_activity_type_gestao_contratos"
MODULO = Path(__file__).resolve().parent.parent
PDF = base64.b64encode(b"%PDF-1.4\n% termo de teste s_a\n")


def _migracao(nome):
    """A pós-migração da obra (a pasta ganha o número da versão na integração)."""
    [caminho] = sorted(MODULO.glob("migrations/*/%s" % nome))
    spec = importlib.util.spec_from_file_location("gz_mig_s_a_" + caminho.stem.replace("-", "_"),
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


class _Base(GzClinicaTestCase):
    """Uma unidade própria (o convênio é atendido por ela) com UM gestor: quem recebe é ele, e
    nunca o administrador."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.tipo = cls.env.ref(TIPO_GESTOR)
        cls.todo = cls.env.ref("mail.mail_activity_data_todo")
        cls.admin = cls.env.ref("base.user_admin")
        cls.unidade = cls.env["res.company"].create({"name": "Unidade S_A (obra 2811)"})
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa S_A", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": cls.unidade.id})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família S_A", "convenio_id": cls.coop.id, "vigencia_inicio": "2020-01-01",
            "permanencia_meses": 12, "trocas_max": 3, "trocas_periodo_meses": 12,
            "dependentes_max": 5, "taxa_inclusao_dependente": 25.0,
            "quarentena_reinclusao_dias": 0})
        cls.gestor = new_test_user(
            cls.env, login="s_a_gestor", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.recepcao = new_test_user(
            cls.env, login="s_a_recepcao", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_recepcao")
        cls.n = 0

    def _pessoa(self, nome, **extra):
        type(self).n += 1
        return self._gz_paciente("%s s_a %02d" % (nome, self.n),
                                 vat=_cpf("7%02d81%04d" % (self.n, self.n)), **extra)

    def _familia(self, dependentes=1, **extra):
        type(self).n += 1
        titular = self.Vinculo.create({
            "paciente_id": self._pessoa("Titular", **extra).id, "convenio_id": self.coop.id,
            "numero_identificacao": "UC-S-A-%d" % self.n,
            "data_adesao": self.hoje - relativedelta(days=90)})
        titular.gz_registrar_aceite("presencial", "termo de teste s_a")
        deps = self.Vinculo.browse()
        for i in range(dependentes):
            deps |= self.Vinculo.create({
                "paciente_id": self._pessoa("Dep%d" % i).id, "convenio_id": self.coop.id,
                "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
                "numero_identificacao": titular.numero_identificacao})
        return titular, deps

    def _atividades(self, registro, resumo=None):
        dominio = [("res_model", "=", registro._name), ("res_id", "=", registro.id)]
        if resumo:
            dominio.append(("summary", "=like", resumo))
        return self.env["mail.activity"].sudo().search(dominio)

    def assertDoGestor(self, atividades, usuarios=None):
        self.assertTrue(atividades, "a tarefa do gestor não foi criada")
        self.assertEqual(atividades.activity_type_id, self.tipo,
                         "a tarefa do ciclo do contrato é do tipo da caixa \"Para o gestor\"")
        if usuarios is not None:
            self.assertEqual(atividades.user_id, usuarios)


# ── F2.1: o tipo da caixa "Para o gestor" em cada assunto ───────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_a")
class TestSaCaixaDoGestor(_Base):

    def test_pedido_de_transferencia_e_aviso_da_cooperativa(self):
        titular, deps = self._familia()
        pedido = self.env["gz.clinica.transferencia"].with_user(self.recepcao)._gz_preparar(
            titular, deps, "sai", "obito", "", PDF, "certidao.pdf", PDF, "termo.pdf")
        self.assertDoGestor(self._atividades(pedido), self.gestor)
        titular._gz_transferencia_avisar_cooperativa(deps.paciente_id)
        self.assertDoGestor(self._atividades(titular.paciente_id, "Avisar a cooperativa%"),
                            self.gestor)

    def test_troca_de_cooperativa(self):
        titular, _deps = self._familia(dependentes=0)
        anterior, _ = self._familia(dependentes=0)
        titular._gz_troca_avisar_cooperativa_antiga(anterior, "999")
        self.assertDoGestor(self._atividades(titular.paciente_id, "Avisar a cooperativa antiga%"),
                            self.gestor)

    def test_multa_do_contrato_anterior(self):
        titular, _deps = self._familia(dependentes=0)
        with patch.object(type(self.Vinculo), "gz_multas_em_aberto",
                          return_value=[{"texto": "R$ 150,00 do contrato de 2025"}]):
            texto = titular._gz_registrar_multa_em_aberto()
        self.assertTrue(texto)
        self.assertDoGestor(self._atividades(titular.paciente_id, "Conferir a multa%"),
                            self.gestor)

    def test_falecimento_a_confirmar_e_nao_confirmado(self):
        pessoa = self._pessoa("Falecido")
        segunda = fields.Datetime.to_datetime("2026-11-09 15:00:00")
        with freeze_time(segunda):
            pessoa._gz_registrar_falecimento(date(2026, 11, 8), self.recepcao, self.unidade)
        self.assertDoGestor(self._atividades(pessoa, "Confirmar falecimento"), self.gestor)
        with freeze_time(segunda + timedelta(days=8)):
            self.env["res.partner"]._gz_cron_falecimento_sem_confirmacao()
        self.assertDoGestor(self._atividades(pessoa, "Falecimento não confirmado%"), self.gestor)

    def test_familia_do_falecido(self):
        titular, _deps = self._familia()
        criadas = titular.paciente_id._gz_falecimento_tarefa_familia(self.gestor)
        self.assertTrue(criadas)
        self.assertDoGestor(self._atividades(titular.paciente_id, "Transferir ou cancelar%"))

    def test_aditivo_que_pedia_trocar_o_email(self):
        titular, _deps = self._familia(dependentes=0, email="antes.s_a@example.com")
        titular.gz_aplicar_aditivo({"titular": {"email": "depois.s_a@example.com"},
                                    "rotulos": ["e-mail"]}, evidencia="TADIT/S_A")
        self.assertDoGestor(self._atividades(titular.paciente_id, "Chame para o Atualizar%"),
                            self.gestor)

    def test_uc_com_mais_de_um_titular_vai_ao_gestor_da_unidade(self):
        """F2.1 + F2.2: antes, "To-Do" ao `base.user_admin` fixo."""
        titular, _deps = self._familia(dependentes=0)
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET gz_uc_legado = true "
                            "WHERE id = %s", (titular.id,))
        self.env.invalidate_all()
        feitas = self.Vinculo._gz_uc_legado_avisar()
        self.assertDoGestor(feitas.filtered(lambda a: a.res_id == self.coop.id), self.gestor)
        self.assertFalse(self.Vinculo._gz_uc_legado_avisar().filtered(
            lambda a: a.res_id == self.coop.id), "não duplica")

    def test_dependente_de_mais_de_um_titular_vai_ao_gestor_da_unidade(self):
        _titular, deps = self._familia()
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET gz_titular_unico_legado = "
                            "true WHERE id = %s", (deps.id,))
        self.env.invalidate_all()
        feitas = self.Vinculo._gz_titular_unico_legado_avisar()
        self.assertDoGestor(feitas.filtered(lambda a: a.res_id == deps.paciente_id.id),
                            self.gestor)

    def test_nenhum_assunto_do_ciclo_usa_o_tipo_generico(self):
        """A lista do ENG-3 no núcleo: nenhum desses arquivos agenda com "To-Do"."""
        arquivos = ("vinculo_multa_aberta", "vinculo_transferencia", "vinculo_troca_convenio",
                    "paciente_eventos", "vinculo_confirmacao", "aditivo",
                    "vinculo_mudar_titular", "vinculo_uc_titular")
        for nome in arquivos:
            fonte = (MODULO / "models" / ("%s.py" % nome)).read_text(encoding="utf-8")
            self.assertNotIn("mail.mail_activity_data_todo", fonte, nome)
            self.assertIn("TIPO_GESTOR", fonte, nome)


# ── F2.1: a pós-migração ───────────────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_a")
class TestSaMigracaoTipoGestor(_Base):

    def _todo(self, registro, resumo, **vals):
        return self.env["mail.activity"].sudo().create(dict({
            "res_model_id": self.env["ir.model"]._get_id(registro._name),
            "res_id": registro.id, "activity_type_id": self.todo.id, "summary": resumo,
            "user_id": self.gestor.id}, **vals))

    def test_troca_so_as_abertas_dos_assuntos_do_ciclo(self):
        pessoa = self._pessoa("Migração")
        confirmar = self._todo(pessoa, "Confirmar falecimento")
        multa = self._todo(pessoa, "Conferir a multa do contrato anterior de %s" % pessoa.name)
        legado = self._todo(self.coop, "UC com mais de um titular: resolver")
        outra = self._todo(pessoa, "Cobrar resposta do convênio")
        feita = self._todo(pessoa, "Transferir ou cancelar sem multa")
        feita.action_feedback(feedback="feito")
        feita = self.env["mail.activity"].sudo().with_context(active_test=False).search(
            [("id", "=", feita.id)])
        tipo_feita = feita.activity_type_id
        modulo = _migracao("post-tipo_gestor.py")
        modulo.migrate(self.env.cr, "19.0.85.7.0")
        self.assertEqual((confirmar | multa | legado).activity_type_id, self.tipo)
        self.assertEqual(outra.activity_type_id, self.todo, "outro assunto fica como está")
        if feita:
            self.assertEqual(feita.activity_type_id, tipo_feita, "a concluída fica como está")
        self.assertEqual(modulo.trocar_tipo(self.env), {}, "idempotente")
        modulo.migrate(self.env.cr, None)    # instalação nova: nada


# ── F2.2: uma regra só de quem recebe ──────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_a")
class TestSaQuemRecebe(_Base):

    def test_inativo_nunca_recebe_mesmo_sem_active_test(self):
        inativo = new_test_user(
            self.env, login="s_a_gestor_inativo", company_id=self.unidade.id,
            company_ids=[(6, 0, self.unidade.ids)],
            groups="base.group_user,gz_clinica.group_gestor")
        inativo.active = False
        # (a unidade não tem responsáveis da adesão: vale a regra do núcleo, os gestores dela)
        responsaveis = self.unidade.with_context(active_test=False)._gz_contato_responsaveis()
        self.assertEqual(responsaveis, self.gestor)

    def test_sem_gestor_apto_vai_ao_administrador(self):
        vazia = self.env["res.company"].create({"name": "Unidade sem gestor S_A"})
        inativo = new_test_user(
            self.env, login="s_a_gestor_so_inativo", company_id=vazia.id,
            company_ids=[(6, 0, vazia.ids)], groups="base.group_user,gz_clinica.group_gestor")
        inativo.active = False
        self.assertEqual(vazia.with_context(active_test=False)._gz_contato_responsaveis(),
                         self.admin)


# ── F3.1: o aceite paralelo do vínculo congelado ───────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_a")
class TestSaAceiteCongelado(_Base):

    def setUp(self):
        super().setUp()
        type(self).n += 1
        self.titular = self.Vinculo.create({
            "paciente_id": self._pessoa("Aceite", phone="+55 48 99812-%04d" % self.n,
                                        email="aceite%d.s_a@example.com" % self.n).id,
            "convenio_id": self.coop.id, "numero_identificacao": "UC-S-A-AC-%d" % self.n})

    def test_codigo_recusado_pelo_servidor(self):
        enviados = []
        with patch.object(type(self.titular), "_gz_enviar_codigo_aceite",
                          lambda self_, tel, texto: enviados.append(texto) or True):
            with self.assertRaisesRegex(UserError, "aceite por código foi desativado"):
                self.titular.gz_enviar_codigo_aceite()
            with self.assertRaisesRegex(UserError, "aceite por código foi desativado"):
                self.titular.gz_confirmar_codigo_aceite("123456")
            assistente = self.env["gz.clinica.aceite.wizard"].create(
                {"vinculo_id": self.titular.id, "metodo": "whatsapp"})
            with self.assertRaisesRegex(UserError, "aceite por código foi desativado"):
                assistente.action_enviar_codigo()
        self.assertFalse(enviados, "nenhum código saiu")
        self.assertFalse(self.titular.sudo().aceite_codigo_hash)
        self.assertEqual(self.titular.aceite_estado, "pendente")

    def test_assistente_so_com_o_termo_em_papel(self):
        arch = etree.fromstring(self.env["gz.clinica.aceite.wizard"].get_views(
            [(self.env.ref("gz_clinica.view_gz_aceite_wizard").id, "form")])["views"]["form"]["arch"])
        botoes = {b.get("name") for b in arch.iter("button")}
        self.assertNotIn("action_enviar_codigo", botoes)
        self.assertIn("action_confirmar", botoes)
        # o meio não se escolhe: só leitura (o `gz_contratos_clinica` herda o `invisible`)
        [metodo] = arch.xpath("//field[@name='metodo']")
        self.assertIn(metodo.get("readonly"), ("1", "True", "true"))
        [proprio] = etree.fromstring(self.env.ref("gz_clinica.view_gz_aceite_wizard").arch).xpath(
            "//field[@name='metodo']")
        self.assertEqual((proprio.get("invisible"), proprio.get("readonly")), ("1", "1"))
        self.assertFalse(arch.xpath("//field[@name='codigo'] | //field[@name='telefone']"))
        self.assertEqual(self.env["gz.clinica.aceite.wizard"].default_get(["metodo"])["metodo"],
                         "presencial")

    def test_guarda_o_papel_e_o_registro_unico_continuam(self):
        self.env["gz.clinica.aceite.wizard"].with_user(self.recepcao).create({
            "vinculo_id": self.titular.id, "arquivo": PDF,
            "arquivo_nome": "termo.pdf"}).action_confirmar()
        self.assertEqual((self.titular.aceite_estado, self.titular.aceite_metodo),
                         ("aceito", "presencial"))
        outro, _ = self._familia(dependentes=0)
        self.assertEqual((outro.aceite_estado, outro.aceite_metodo), ("aceito", "presencial"),
                         "gz_registrar_aceite (o efeito do termo, a troca) continua")


# ── F3.2: "Reincluir sem quarentena" só com quarentena ─────────────────────────────────────
@tagged("post_install", "-at_install", "gz_s_a")
class TestSaReincluirSemQuarentena(_Base):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sistema = new_test_user(cls.env, login="s_a_sistema",
                                    groups="base.group_user,base.group_system")

    def _desligado(self):
        _titular, dep = self._familia()
        dep.with_context(gz_motivo="desligado por engano").write({"ativo": False})
        return dep

    def _inclusoes(self, vinculo):
        return vinculo.evento_ids.filtered(lambda e: e.tipo == "inclusao")

    def test_sem_quarentena_a_opcao_some_e_o_servidor_recusa(self):
        dep = self._desligado()
        assistente = self.env["gz.clinica.vinculo.excecao.wizard"].with_user(self.sistema).create(
            {"vinculo_id": dep.id, "motivo": "engano"})
        self.assertFalse(assistente.tem_quarentena)
        arch = self.env.ref("gz_clinica.view_gz_vinculo_excecao_wizard").arch
        self.assertIn('invisible="not tem_quarentena"', arch)
        inclusoes = len(self._inclusoes(dep))
        with patch.object(type(self.Vinculo), "_gz_cobrar_taxa", autospec=True) as taxa:
            with self.assertRaisesRegex(UserError, "não tem quarentena"):
                dep.with_user(self.sistema).gz_reincluir_sem_quarentena("engano")
            assistente.acao = "reincluir"
            with self.assertRaisesRegex(UserError, "não tem quarentena"):
                assistente.action_confirmar()
        taxa.assert_not_called()
        dep.invalidate_recordset()
        self.assertFalse(dep.ativo)
        self.assertEqual(len(self._inclusoes(dep)), inclusoes)

    def test_desfazer_a_saida_e_o_caminho_e_nao_cobra(self):
        dep = self._desligado()
        adesao = dep.data_adesao
        inclusoes = len(self._inclusoes(dep))
        with patch.object(type(self.Vinculo), "_gz_cobrar_taxa", autospec=True) as taxa:
            self.env["gz.clinica.vinculo.excecao.wizard"].with_user(self.gestor).create(
                {"vinculo_id": dep.id, "motivo": "engano"}).action_confirmar()
        taxa.assert_not_called()
        dep.invalidate_recordset()
        self.assertTrue(dep.ativo)
        self.assertEqual(dep.data_adesao, adesao, "o prazo não recomeça")
        self.assertEqual(len(self._inclusoes(dep)), inclusoes, "não conta como reinclusão")

    def test_guarda_com_quarentena_a_opcao_volta(self):
        plano = self.env["gz.clinica.plano.comercial"].create({
            "name": "Com quarentena S_A", "convenio_id": self.coop.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "quarentena_reinclusao_dias": 30})
        dep = self._desligado()
        with patch.object(type(dep), "_gz_plano_da_familia", return_value=plano):
            assistente = self.env["gz.clinica.vinculo.excecao.wizard"].with_user(
                self.sistema).create({"vinculo_id": dep.id, "motivo": "x"})
            self.assertTrue(assistente.tem_quarentena)
