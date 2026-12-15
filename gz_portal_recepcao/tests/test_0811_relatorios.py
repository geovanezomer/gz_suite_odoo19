# -*- coding: utf-8 -*-
"""Obra 0811 · REL: os Relatórios de contratos (ENG-REL §3; D-V6, D-V7, CD-V4, CD-8, O10, PRD §5-I).

* item 2 — "baixar ≠ enviar": baixar só registra o arquivo; o "Sim" do "Já enviou?" (V4: a pergunta
  única) marca EXATAMENTE o que estava nele (e o "Desfazer" volta, só de quem respondeu, no mesmo
  dia); o "Não vou enviar" saiu (V4); a
  resposta forjada (outra pessoa, outra unidade, número inventado) não marca nada;
* D-V6/CD-V4 — Inclusão, Exclusão e Cancelamento pelo parâmetro `relatorio`; o convênio num selo;
  a cascata do cancelamento conta numa linha só ("N pessoas") e não aparece na Exclusão;
* D-V7 — só "Baixar relatório em PDF" e "Baixar pacote…"; PRD §5-I4: período vazio não baixa;
* O10 (dono, 08/11 22:19) — CPF e UC INTEIROS no PDF e no pacote;
* ENG-REL-6 — o Meu dia não esconde erro com `except Exception`."""
import io
import re
import zipfile
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf

from .comum import AREA, GRUPO, CenarioRecepcao, valor
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

REL = AREA + "/relatorio"


def _cpf_formatado(cpf):
    d = re.sub(r"\D", "", cpf or "")
    return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:])


class CenarioRelatorios(CenarioRecepcao):
    """As cinco unidades + uma inclusão (Rita), uma exclusão (Rogério) e um cancelamento com cascata
    (Jair), no convênio da ALF (também os passeios de navegador, `test_v_relatorios`)."""

    @classmethod
    def _montar_relatorios(cls):
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()
        env = cls.env
        cls.coop1 = cls.dados[cls.u1.id]["coop"]
        Vinculo = env["gz.clinica.paciente.convenio"]
        # inclusão: contrato novo hoje, titular + 1 dependente, termo assinado
        cls.rita = env["res.partner"].create({
            "name": "Rita Relatório Souza", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("123456789")})
        cls.vinc_rita = Vinculo.create({
            "paciente_id": cls.rita.id, "convenio_id": cls.coop1.id,
            "numero_identificacao": "3344556-1", "data_adesao": fields.Date.today()})
        deps = Vinculo._gz_incluir_dependentes(cls.vinc_rita, [
            {"nome": "Ana Relatório Souza", "data_nascimento": "2015-02-03", "sexo": "F",
             "cpf": _cpf("223456789")}], origem="autoatendimento", ativo=True)
        cls._termo(cls.vinc_rita, cls.u1, deps)

        # exclusão: um dependente do Rogério, ontem
        cls.rogerio, _v, (gabriel,) = cls._familia_rel("Rogério Saída Lemos", "523456789", "3070333307",
                                              ["Gabriel Saída Lemos"])
        cls.ev_exclusao = cls._evento_rel(gabriel, cls.rogerio, "exclusao")
        # cancelamento com cascata: o titular e os 2 dependentes na MESMA transação
        cls.jair, vinc_jair, filhos = cls._familia_rel("Jair Cancela Cechinel", "623456789", "3018099081",
                                              ["Lia Cancela Cechinel", "Davi Cancela Cechinel"])
        cls.ev_cancel = cls._evento_rel(vinc_jair, cls.jair, "cancelamento", dias=2)
        cls.ev_cascata = cls._evento_rel(filhos[0], cls.jair, "exclusao", dias=2) \
            | cls._evento_rel(filhos[1], cls.jair, "exclusao", dias=2)

    @classmethod
    def _familia_rel(cls, nome, cpf, uc, dependentes, coop=None):
        """(titular, vínculo do titular, [vínculos dos dependentes]) no convênio `coop` (o da ALF)."""
        env = cls.env
        coop = coop or cls.coop1
        Vinculo = env["gz.clinica.paciente.convenio"]
        titular = env["res.partner"].create({"name": nome, "is_paciente": True,
                                             "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf(cpf)})
        vinculo = Vinculo.create({"paciente_id": titular.id, "convenio_id": coop.id,
                                  "numero_identificacao": uc,
                                  "data_adesao": fields.Date.today() - timedelta(days=90)})
        filhos = []
        for dep in dependentes:
            pessoa = env["res.partner"].create({"name": dep, "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO})
            filhos.append(Vinculo.with_context(gz_transferencia=MARCA).create({
                "paciente_id": pessoa.id, "convenio_id": coop.id,
                "tipo_titularidade": "dependente", "titular_id": titular.id,
                "numero_identificacao": uc + "D"}))
        return titular, vinculo, filhos

    @classmethod
    def _evento_rel(cls, vinculo, titular, tipo, dias=1, coop=None, motivo=False):
        return cls.env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinculo.id, "paciente_id": vinculo.paciente_id.id,
            "titular_id": titular.id, "convenio_id": (coop or cls.coop1).id, "tipo": tipo,
            "motivo": motivo, "data": fields.Datetime.now() - timedelta(days=dias)})

    # ── apoio (a recepcionista da ALF, logada no setUp) ─────────────────
    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self._entrar(self.recep1)

    def _pagina(self, relatorio="inclusao", periodo="7", **datas):
        extra = "".join("&%s=%s" % par for par in datas.items())
        return self.url_open("%s?relatorio=%s&periodo=%s%s" % (REL, relatorio, periodo, extra)).text

    def _baixar(self, relatorio="inclusao", periodo="7", formato="pdf", **datas):
        html = self._pagina(relatorio, periodo, **datas)
        return self.url_open("%s/%s" % (REL, formato), data=dict({
            "csrf_token": self._csrf(html), "relatorio": relatorio, "periodo": periodo,
            "chave": valor(html, "chave")}, **datas), allow_redirects=False)

    def _exportacoes(self, usuario=None):
        return self.env["gz.recepcao.exportacao"].sudo().search(
            [("usuario_id", "=", (usuario or self.recep1).id)], order="id")

    def _ciclos(self, eventos):
        return self.env["gz.recepcao.cooperativa"].sudo().search([("evento_id", "in", eventos.ids)])

    def _responder(self, exportacao, resposta, relatorio="inclusao"):
        html = self._pagina(relatorio)
        return self.url_open(REL + "/enviou", data={
            "csrf_token": self._csrf(html), "exportacao": str(exportacao.id), "resposta": resposta,
            "relatorio": relatorio, "periodo": "7"}, allow_redirects=False)

    def _desfazer(self, exportacao, relatorio="exclusao"):
        html = self._pagina(relatorio)
        return self.url_open(REL + "/enviou/desfazer", data={
            "csrf_token": self._csrf(html), "exportacao": str(exportacao.id),
            "relatorio": relatorio}, allow_redirects=False)

    def _logs(self, ato):
        return self.env["gz.recepcao.log"].sudo().search(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", ato)])


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestRelatorios0811(CenarioRelatorios, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_relatorios()

    # ── item 2: baixar ≠ enviar ─────────────────────────────────────────
    def test_baixar_nao_marca_enviado_e_pergunta(self):
        resposta = self._baixar("exclusao")
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Gabriel Saída Lemos", resposta.text)
        # nada marcado como enviado: só o registro do arquivo
        self.assertFalse(self._ciclos(self.ev_exclusao).filtered("enviado_em"))
        exportacao = self._exportacoes()
        self.assertEqual(len(exportacao), 1)
        self.assertEqual((exportacao.tipo, exportacao.formato, exportacao.linhas),
                         ("exclusao", "pdf", 1))
        self.assertEqual(exportacao.evento_ids, self.ev_exclusao)
        # a pergunta (PRD §5-I1) na próxima vez que a página abre
        html = self._pagina("exclusao")
        # V4 (dono, 09/11 19:04): UMA pergunta só — "Já enviou?", com "Sim" e "Ainda não"
        self.assertIn("Já enviou?", html)
        self.assertIn("Baixar não conta como envio.", html)
        self.assertRegex(html, r'value="sim"[^>]*>Sim</button>')
        self.assertNotIn("Não vou enviar", html)

    def test_sim_marca_exatamente_o_que_estava_no_arquivo(self):
        self._baixar("exclusao")
        exportacao = self._exportacoes()
        # depois do download, uma exclusão nova no mesmo período: NÃO estava no arquivo
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        nova = self.env["res.partner"].create({"name": "Nina Depois Lemos", "is_paciente": True,
                                               "data_nascimento": NASCIMENTO_ADULTO})
        vinc = Vinculo.with_context(gz_transferencia=MARCA).create({
            "paciente_id": nova.id, "convenio_id": self.coop1.id,
            "tipo_titularidade": "dependente", "titular_id": self.rogerio.id,
            "numero_identificacao": "x"})
        depois = self.env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinc.id, "paciente_id": nova.id, "titular_id": self.rogerio.id,
            "convenio_id": self.coop1.id, "tipo": "exclusao", "data": fields.Datetime.now()})
        resposta = self._responder(exportacao, "sim", "exclusao")
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(self._ciclos(self.ev_exclusao).enviado_em)
        self.assertEqual(self._ciclos(self.ev_exclusao).exportacao_id, exportacao)
        self.assertFalse(self._ciclos(depois).filtered("enviado_em"))
        self.assertEqual(exportacao.resposta, "sim")
        registro = self._logs("confirmou_envio")
        self.assertEqual(len(registro), 1)
        self.assertIn("Relatório de exclusão", registro.campo)
        self.assertIn("por declaração", registro.campo)
        # PRD §5-I2: o "Sim" de hoje na página, com o Desfazer; a pergunta saiu
        html = self._pagina("exclusao")
        self.assertIn("Registrado: enviado à", html)
        self.assertIn("Desfazer", html)
        self.assertNotIn('aria-labelledby="gz-rel-enviou-%d"' % exportacao.id, html)

    def test_baixar_duas_vezes_e_uma_pergunta_so(self):
        """Dono (10/11): baixar o MESMO relatório duas vezes (cada vez de uma página aberta) fazia
        duas perguntas "Já enviou?". Agora é uma só, e o "Sim" responde as duas."""
        self._baixar("exclusao")
        self._baixar("exclusao", formato="pacote")
        self._baixar("exclusao")
        exportacoes = self._exportacoes()
        self.assertEqual(len(exportacoes), 3)
        self.assertEqual(len(set(exportacoes.mapped("chave"))), 3, "cada download de uma página")
        html = self._pagina("exclusao")
        # a faixa da pergunta (sem contar a pergunta escondida que o JS mostra logo após baixar)
        self.assertEqual(len(re.findall(r'aria-labelledby="gz-rel-enviou-\d+"', html)), 1)
        self.assertEqual(self._responder(exportacoes[:1], "sim", "exclusao").status_code, 303)
        self.assertEqual(set(exportacoes.mapped("resposta")), {"sim"})
        self.assertNotRegex(self._pagina("exclusao"), r'aria-labelledby="gz-rel-enviou-\d+"')

    def test_desfazer_alcanca_o_mesmo_grupo_do_sim(self):
        """V15: o "Sim" responde os downloads do MESMO relatório (de páginas diferentes); o
        "Desfazer" — por qualquer um deles — volta TODOS, e a lista mostra UM "Sim" (vermelho
        contra 98bb7ec: o "Desfazer" só voltava a página do arquivo escolhido e o ciclo ficava
        "enviado" pelo outro download)."""
        self._baixar("exclusao")
        self._baixar("exclusao")
        exportacoes = self._exportacoes()
        self.assertEqual(len(set(exportacoes.mapped("chave"))), 2)
        self._responder(exportacoes[:1], "sim", "exclusao")
        self.assertEqual(set(exportacoes.mapped("resposta")), {"sim"})
        self.assertTrue(self._ciclos(self.ev_exclusao).filtered("enviado_em"))
        html = self._pagina("exclusao")
        self.assertEqual(html.count("/relatorio/enviou/desfazer"), 1, "um \"Sim\", um Desfazer")
        self.assertEqual(self._desfazer(exportacoes[1:], "exclusao").status_code, 303)
        exportacoes.invalidate_recordset()
        self.assertFalse(any(exportacoes.mapped("resposta")))
        self.assertFalse(self._ciclos(self.ev_exclusao).filtered("enviado_em"))

    def test_nao_vou_enviar_saiu(self):
        """V4 (dono, 09/11 19:04): o "Não vou enviar" saiu — a resposta "nao" não grava nada."""
        self._baixar("exclusao")
        exportacao = self._exportacoes()
        resposta = self._responder(exportacao, "nao", "exclusao")
        self.assertIn("aviso=envio_sem_arquivo", resposta.headers["Location"])
        self.assertFalse(exportacao.resposta)
        self.assertFalse(self._ciclos(self.ev_exclusao).filtered("enviado_em"))
        self.assertFalse(self._logs("confirmou_envio"))

    def test_resposta_forjada_nao_marca(self):
        self._baixar("exclusao")
        exportacao = self._exportacoes()
        # outra recepcionista (outra unidade) tenta responder pelo número
        self._entrar(self.recep[self.u2.id])
        html = self.url_open(REL).text
        resposta = self.url_open(REL + "/enviou", data={
            "csrf_token": self._csrf(html), "exportacao": str(exportacao.id), "resposta": "sim"},
            allow_redirects=False)
        self.assertIn("aviso=envio_sem_arquivo", resposta.headers["Location"])
        self.assertFalse(exportacao.resposta)
        self.assertFalse(self._ciclos(self.ev_exclusao).filtered("enviado_em"))
        # e o registro do download não se muda nem se apaga por fora da área
        with self.assertRaises(AccessError):
            exportacao.with_user(self.recep1).write({"resposta": "sim"})

    def test_desfazer_volta_e_so_quem_respondeu(self):
        self._baixar("exclusao")
        exportacao = self._exportacoes()
        self._responder(exportacao, "sim", "exclusao")
        self.assertTrue(self._ciclos(self.ev_exclusao).enviado_em)
        # outra pessoa da MESMA unidade não desfaz
        colega = new_test_user(self.env, login="rc_rel_colega", name="Clara Colega",
                               groups="base.group_portal,%s" % GRUPO, company_id=self.u1.id,
                               company_ids=[(6, 0, self.u1.ids)])
        self._entrar(colega)
        html = self.url_open(REL).text
        self.url_open(REL + "/enviou/desfazer", data={
            "csrf_token": self._csrf(html), "exportacao": str(exportacao.id)}, allow_redirects=False)
        self.assertTrue(self._ciclos(self.ev_exclusao).enviado_em)
        self.assertEqual(exportacao.resposta, "sim")
        # quem respondeu desfaz: o "a enviar" volta e a pergunta reaparece
        self._entrar(self.recep1)
        html = self._pagina("exclusao")
        resposta = self.url_open(REL + "/enviou/desfazer", data={
            "csrf_token": self._csrf(html), "exportacao": str(exportacao.id),
            "relatorio": "exclusao"}, allow_redirects=False)
        self.assertIn("aviso=envio_desfeito", resposta.headers["Location"])
        self.assertFalse(self._ciclos(self.ev_exclusao).filtered("enviado_em"))
        self.assertFalse(exportacao.resposta)
        self.assertEqual(len(self._logs("desfez_envio")), 1)
        self.assertIn("Já enviou?", self._pagina("exclusao"))

    # ── D-V6 / CD-V4: os três relatórios ────────────────────────────────
    def test_tres_relatorios_pelo_parametro_relatorio(self):
        html = self._pagina("exclusao")
        self.assertIn("Relatório de exclusão", html)
        self.assertIn(">Quem saiu<", html)
        self.assertIn("Gabriel Saída Lemos", html)
        self.assertIn("Registrado pelo gestor", html)
        self.assertNotIn('name="tipo"', html)
        self.assertIn('name="relatorio"', html)
        # a cascata do cancelamento não é "exclusão": conta na linha do cancelamento
        self.assertNotIn("Lia Cancela Cechinel", html)
        html = self._pagina("cancelamento")
        self.assertIn("Relatório de cancelamento", html)
        self.assertIn("Jair Cancela Cechinel", html)
        self.assertIn("3 pessoas", html)
        self.assertNotIn("Gabriel Saída Lemos", html)
        # o forjado vira inclusão (não erro)
        self.assertIn("Relatório de inclusão", self._pagina("<b>"))

    def test_convenio_no_selo_e_so_os_dois_downloads(self):
        html = self._pagina()
        # o literal (os nomes do cenário: `gz_adesao_nome` do convênio e o nome da unidade)
        self.assertIn("Coop Conferência ALF · o da unidade Convsul ALF", html)
        # a aba transitória leva aos três (ENG-REL §4)
        self.assertIn("Relatórios de contratos", self.url_open(AREA).text)
        self.assertNotIn('id="gz-rconv"', html)
        self.assertIn("Baixar relatório em PDF", html)
        self.assertIn("Baixar pacote (relatório + contratos em PDF)", html)
        self.assertNotIn("Enviar à cooperativa", html)
        self.assertNotIn("Exportar", html)

    def test_periodo_vazio_nao_baixa(self):
        antes = (self.u1._gz_hoje() - timedelta(days=300)).isoformat()
        html = self._pagina("exclusao", "intervalo", de=antes, ate=antes)
        self.assertIn("Nenhuma exclusão no período.", html)
        self.assertIn("Nada para baixar neste período.", html)
        self.assertEqual(len(re.findall(r'data-gz-exportar="[a-z]+"\s+disabled', html)), 2, html)
        # o POST forjado também não baixa nem registra
        resposta = self._baixar("exclusao", "intervalo", de=antes, ate=antes)
        self.assertNotIn("application/pdf", resposta.headers.get("Content-Type", ""))
        self.assertIn("Não há relatório para baixar", resposta.text)
        self.assertFalse(self._exportacoes())
        self.assertFalse(self._logs("exportou_relatorio"))

    # ── O10: o PDF e o pacote da cooperativa sem máscara ───────────────
    def test_pdf_e_pacote_sem_mascara(self):
        """O10 (dono, 08/11 22:19): "PDF e pacote à cooperativa não podem ir mascarados"."""
        cpf = _cpf_formatado(self.rogerio.vat)
        resposta = self._baixar("exclusao")
        self.assertIn(cpf, resposta.text)
        self.assertIn("3070333307", resposta.text)
        self.assertNotIn("***.", resposta.text)
        resposta = self._baixar("cancelamento", formato="pacote")
        self.assertEqual(resposta.headers["Content-Type"], "application/zip")
        pacote = zipfile.ZipFile(io.BytesIO(resposta.content))
        relatorio = [n for n in pacote.namelist() if n.startswith("Relatorio_")][0]
        self.assertTrue(relatorio.endswith("_cancelamento.html"), relatorio)
        texto = pacote.read(relatorio).decode()
        self.assertIn(_cpf_formatado(self.jair.vat), texto)
        self.assertIn("3018099081", texto)
        self.assertNotIn("***.", texto)
        self.assertEqual(self._exportacoes().mapped("formato"), ["pdf", "pacote"])


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestMeuDiaSemExceptException(CenarioRecepcao, HttpCase):
    """ENG-REL-6: o "except Exception" do Meu dia (`models/fr13.py`) escondia QUALQUER erro como
    "0 parados" — o erro de verdade tem de aparecer."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()

    def test_erro_nao_vira_zero(self):
        Consulta = self.env["gz.recepcao.consulta"].sudo()
        Adesao = self.env["gz.clinica.adesao"].sudo()
        esperando = Adesao.search(Consulta._gz_dominio_aba(self.u1, "esperando"), limit=1)
        self.assertTrue(esperando, "o cenário precisa de um pedido em Esperando")
        with patch.object(type(Adesao), "_gz_parado_movimentacao",
                          side_effect=ZeroDivisionError("teste")):
            with self.assertRaises(ZeroDivisionError):
                Consulta._gz_meu_dia_texto(self.u1)
