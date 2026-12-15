# -*- coding: utf-8 -*-
"""FR6 (dono, 24/10/2026) na Gestão de Contratos:

1. "Novo Contrato de Dependentes" LARANJA com texto escuro, contraste AA (obra 0811 · REL: o laranja
   volta ao do mockup, #ef8120, com o texto `--cv-tinta-fixa` — 4,8:1 — no lugar do #EF781E/#2A1300;
   obra 0811 · L2, CD-V3 Q1 do dono: o "Contrato novo" do Meu dia e do Esperando é o primário teal do
   mockup, e o laranja com texto escuro fica para o acento — o "Ligar" — com o mesmo contraste AA);
2. Relatório de inclusão: "Visualizar" na MESMA linha dos chips de período e das datas (obra 0811,
   CD-V3 Q1: o primário é teal; o "Visualizar" é botão de contorno); D-V7: "Baixar relatório em PDF"
   (o mesmo PDF) e "Baixar pacote (relatório + contratos em PDF)": um ZIP com o PDF do relatório e o PDF ASSINADO de cada termo das linhas, nomes
   limpos, LEIA-ME.txt com o que faltou, teto de contratos, as regras de segurança do PDF e o
   registro "exportou_pacote" com quantos contratos;
3. CPF e celular SEM máscara em toda a área (ficha em todas as abas, titular e dependentes,
   "Celular confirmado", listas, busca — ampliação do dono, 24/10 09:18); a abertura da ficha fica
   no registro ("CPF e celular completos"); O10 (dono, 08/11 22:19): o PDF e o pacote da cooperativa
   também saem inteiros;
4. a foto da conferência se arrasta com zoom (mouse e dedo), Ctrl + roda amplia, girar continua,
   trocar de foto ou voltar ao zoom 1 centraliza — tours a 390 (toque) e 1280;
5. o Contrato de Dependentes: o código da assinatura vai por WhatsApp E e-mail (CPF novo: os
   digitados; CPF com cadastro: os do cadastro) e os textos da tela dizem isso.

(O item 6, assinatura em papel, ficou para outra rodada: notas_r6.md.)"""
import io
import re
import zipfile
from datetime import timedelta
from unittest.mock import patch

import odoo
from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.tests.comum import contato_de_teste
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import _M2

from .comum import AREA, CenarioRecepcao, senha
from .test_r1_tours import UTIL
from . import test_r2_contrato_dependentes as r2
from .test_r2_contrato_dependentes import CELULAR_DA_PESSOA, NOVO  # noqa: I001
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

REL = AREA + "/relatorio"
PACOTE = REL + "/pacote"
BOTAO_NOVO = '<a class="gz-btn" href="/recepcao/contratos/contrato/novo">'
#: D-V7 / PRD §5-I4 (obra 0811 · REL): o vazio do tipo + "não há pacote para baixar"
SEM_LINHAS = "Nenhuma inclusão no período. Não há pacote para baixar: escolha outro período."


def _luminancia(cor):
    canais = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(a, b):
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _texto(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _celular_formatado(numero):
    d = re.sub(r"\D", "", numero or "")
    d = d[2:] if d.startswith("55") and len(d) in (12, 13) else d
    return "(%s) %s-%s" % (d[:2], d[2:-4], d[-4:])


def _cpf_formatado(cpf):
    d = re.sub(r"\D", "", cpf or "")
    return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:])


@tagged("post_install", "-at_install", "gz_up_fr6", "gz_portal_recepcao")
class TestFR6Area(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()
        env = cls.env
        Vinculo = env["gz.clinica.paciente.convenio"]
        cls.coop1 = cls.dados[cls.u1.id]["coop"]
        cls.coop1.name = "COOPERA Teste"
        # 1. contrato novo com 2 dependentes e o termo ASSINADO (com o PDF final)
        cls.rita = env["res.partner"].create({
            "name": "Rita Relatório Souza", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("123456789")})
        cls.vinc_rita = Vinculo.create({
            "paciente_id": cls.rita.id, "convenio_id": cls.coop1.id,
            "numero_identificacao": "3344556-1", "data_adesao": fields.Date.today()})
        deps = Vinculo._gz_incluir_dependentes(cls.vinc_rita, [
            {"nome": "Ana Relatório Souza", "data_nascimento": "2015-02-03", "sexo": "F",
             "cpf": _cpf("223456789")},
            {"nome": "Bruno Relatório Souza", "data_nascimento": "2012-02-03", "sexo": "M",
             "cpf": _cpf("323456789")}], origem="autoatendimento", ativo=True)
        cls.termo_rita = cls._termo(cls.vinc_rita, cls.u1, deps)
        cls.termo_rita.with_context(gz_contrato_interno=True).write(
            {"data_assinatura": fields.Datetime.now() - timedelta(minutes=2)})
        # 2. contrato com dependente e termo assinado, mas SEM o PDF assinado no sistema
        cls.tiago = env["res.partner"].create({
            "name": "Tiago Sem Pdf Moraes", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("423456789")})
        cls.vinc_tiago = Vinculo.create({
            "paciente_id": cls.tiago.id, "convenio_id": cls.coop1.id,
            "numero_identificacao": "3344557-2", "data_adesao": fields.Date.today()})
        deps_tiago = Vinculo._gz_incluir_dependentes(cls.vinc_tiago, [
            {"nome": "Caio Sem Pdf Moraes", "data_nascimento": "2016-02-03", "sexo": "M",
             "cpf": _cpf("523456789")}], origem="autoatendimento", ativo=True)
        cls.termo_tiago = cls._termo(cls.vinc_tiago, cls.u1, deps_tiago)
        cls.termo_tiago.with_context(gz_contrato_interno=True).write(
            {"data_assinatura": fields.Datetime.now() - timedelta(minutes=2)})
        env["ir.attachment"].sudo().search([
            ("res_model", "=", "gz.sign.request"), ("res_id", "=", cls.termo_tiago.request_id.id),
            ("res_field", "=", "documento_assinado")]).unlink()
        cls.termo_tiago.request_id.invalidate_recordset()
        # 3. inclusão feita direto no Odoo, sem termo digital (assinado em papel)
        cls.dep_papel = env["res.partner"].create({"name": "Nina Papel Lima", "is_paciente": True,
                                                   "data_nascimento": NASCIMENTO_ADULTO})
        marina = cls.dados[cls.u1.id]["titular"]
        vinc_dep = Vinculo.with_context(gz_transferencia=MARCA).create({
            "paciente_id": cls.dep_papel.id, "convenio_id": cls.coop1.id,
            "tipo_titularidade": "dependente", "titular_id": marina.id, "ativo": False,
            "numero_identificacao": "5511234-1N"})
        env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinc_dep.id, "paciente_id": cls.dep_papel.id,
            "titular_id": marina.id, "convenio_id": cls.coop1.id, "tipo": "inclusao",
            "data": fields.Datetime.now()})

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self._entrar(self.recep1)

    def _pacote(self, **dados):
        html = self.url_open(REL).text
        valores = {"csrf_token": self._csrf(html), "periodo": "7"}
        valores.update(dados)
        return self.url_open(PACOTE, data=valores, allow_redirects=False)

    def _logs(self, ato, usuario=None):
        return self.env["gz.recepcao.log"].search(
            [("usuario_id", "=", (usuario or self.recep1).id), ("ato", "=", ato)])

    # ── 1. o botão laranja ───────────────────────────────────────────────
    def test_novo_contrato_de_dependentes_laranja(self):
        # obra 0811 (L2, Q1): o "Contrato novo" no Meu dia e no Esperando é o primário teal; o
        # laranja com texto escuro é o do "Ligar" da fila (o acento)
        for url in (AREA, AREA + "?aba=esperando"):
            html = self.url_open(url).text
            self.assertIn(BOTAO_NOVO, html, url)
            self.assertIn("Contrato novo", html, url)
        css = self.url_open("/gz_portal_recepcao/static/src/css/area.css").text
        # o pedido do dono (FR6): laranja com texto ESCURO, contraste AA — agora pelos tokens
        self.assertIn(".gz-btn-laranja { background: var(--cv-laranja); border-color: "
                      "var(--cv-laranja); color: var(--cv-tinta-fixa); }", css)
        self.assertNotIn("#2A1300", css)
        laranja = re.search(r"--cv-laranja:\s*(#[0-9a-fA-F]{6})", css).group(1)
        texto = re.search(r"--cv-tinta-fixa:\s*(#[0-9a-fA-F]{6})", css).group(1)
        self.assertEqual(laranja.lower(), "#ef8120")
        self.assertGreaterEqual(_contraste(texto, laranja), 4.5)

    # ── 2a/2b. Visualizar e os rótulos dos exports ────────────────────────
    def test_visualizar_laranja_na_linha_dos_periodos(self):
        html = self.url_open(REL).text
        self.assertIsNone(re.search(r">\s*Ver\s*<", html), "o botão ainda se chama Ver")
        linha = re.search(r'<div class="gz-rel-linha">(.*?)</div>', html, re.S).group(1)
        for esperado in ('name="periodo"', 'value="intervalo"', 'name="de"', 'name="ate"',
                         "Visualizar", "gz-btn gz-btn-contorno"):
            self.assertIn(esperado, linha)

    def test_exportar_apenas_relatorio_e_o_mesmo_pdf(self):
        html = self.url_open(REL).text
        # D-V7 (obra 0811): só os dois "Baixar"; nenhum "Enviar à cooperativa"
        self.assertIn("Baixar relatório em PDF", html)
        self.assertIn("Baixar pacote (relatório + contratos em PDF)", html)
        self.assertNotIn("Exportar APENAS Relatório", html)
        self.assertNotIn("Enviar à cooperativa", html)
        self.assertIn('action="/recepcao/contratos/relatorio/pdf"', html)
        self.assertIn('action="/recepcao/contratos/relatorio/pacote"', html)
        resposta = self.url_open(REL + "/pdf", data={"csrf_token": self._csrf(html),
                                                     "periodo": "7"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Rita Relatório Souza", resposta.text)
        self.assertEqual(len(self._logs("exportou_relatorio")), 1)

    # ── 2c. o pacote ─────────────────────────────────────────────────────
    def test_pacote_com_o_relatorio_e_os_termos_assinados(self):
        resposta = self._pacote()
        self.assertEqual(resposta.status_code, 200, resposta.text[-800:])
        self.assertEqual(resposta.headers["Content-Type"], "application/zip")
        hoje = self.u1._gz_hoje()
        periodo = "%s_a_%s" % ((hoje - timedelta(days=6)).strftime("%d-%m"), hoje.strftime("%d-%m"))
        # FR9 (dono, 24/10): o ZIP só com o convênio e o intervalo de datas (com o ano)
        self.assertIn("COOPERA_Teste_%s_a_%s.zip" % ((hoje - timedelta(days=6)).strftime(
            "%d-%m-%Y"), hoje.strftime("%d-%m-%Y")), resposta.headers["Content-Disposition"])
        self.assertNotIn("Pacote_", resposta.headers["Content-Disposition"])
        self.assertIn("no-store", resposta.headers["Cache-Control"])
        pacote = zipfile.ZipFile(io.BytesIO(resposta.content))
        nomes = pacote.namelist()
        # o relatório (nos testes o Odoo devolve o HTML do relatório, sem o wkhtmltopdf)
        relatorio = "Relatorio_COOPERA_Teste_%s.html" % periodo
        self.assertIn(relatorio, nomes)
        self.assertIn("Rita Relatório Souza", pacote.read(relatorio).decode())
        # o termo assinado da Rita: o MESMO PDF final do gz_sign (o do QR da linha)
        termo = "%s_Rita_Relatorio_Souza.pdf" % self.termo_rita.name.replace("/", "-")
        self.assertIn(termo, nomes)
        self.assertEqual(pacote.read(termo), self.pdfs[self.termo_rita.id])
        # o que faltou: o termo sem o PDF e a inclusão em papel — no LEIA-ME, sem derrubar
        self.assertIn("LEIA-ME.txt", nomes)
        leia = pacote.read("LEIA-ME.txt").decode("utf-8")
        self.assertIn("Tiago Sem Pdf Moraes", leia)
        self.assertIn(self.termo_tiago.name, leia)
        self.assertIn("o termo não tem o PDF assinado", leia)
        self.assertIn("Marina ALF Lima", leia)
        self.assertIn("assinado em papel", leia)
        self.assertFalse([n for n in nomes if "Tiago" in n])
        self.assertEqual(len(nomes), 3, nomes)
        # o registro: quantos contratos (e o que faltou)
        registro = self._logs("exportou_pacote")
        self.assertEqual(len(registro), 1)
        self.assertTrue(registro.campo.startswith("%d · " % self.coop1.id), registro.campo)
        self.assertIn("1 contrato(s)", registro.campo)
        self.assertIn("2 sem PDF (LEIA-ME)", registro.campo)
        self.assertEqual(registro.empresa_id, self.u1)
        # e a trilha do gz_sign do termo que saiu (como a 2ª via)
        self.assertTrue(self.env["gz.sign.log"].sudo().search_count([
            ("request_id", "=", self.termo_rita.request_id.id), ("acao", "=", "baixado"),
            ("notas", "ilike", "pacote para o convênio")]))

    def test_pacote_sem_linhas_mostra_a_mensagem_sem_zip(self):
        antes = (self.u1._gz_hoje() - timedelta(days=300)).isoformat()
        resposta = self._pacote(periodo="intervalo", de=antes, ate=antes)
        self.assertEqual(resposta.status_code, 200)
        self.assertNotIn("zip", resposta.headers["Content-Type"])
        self.assertIn(SEM_LINHAS, resposta.text)
        self.assertFalse(self._logs("exportou_pacote"))

    def test_pacote_acima_do_teto_nao_sai(self):
        with patch("odoo.addons.gz_portal_recepcao.models.relatorio.PACOTE_CONTRATOS_MAXIMO", 1):
            resposta = self._pacote()
        self.assertNotIn("zip", resposta.headers["Content-Type"])
        self.assertIn("O pacote passa de 1 contratos. Escolha um período menor", resposta.text)
        self.assertFalse(self._logs("exportou_pacote"))

    def test_pacote_nomes_limpos(self):
        from ..models.relatorio import nome_de_arquivo
        self.assertEqual(nome_de_arquivo("TADES/2026/0019"), "TADES-2026-0019")
        self.assertEqual(nome_de_arquivo("Thamys Lima da Rosa"), "Thamys_Lima_da_Rosa")
        self.assertEqual(nome_de_arquivo("João D'Ávila / Côrte"), "Joao_D_Avila_-_Corte")
        self.assertEqual(nome_de_arquivo(""), "sem_nome")
        Relatorio = self.env["gz.recepcao.relatorio"]
        dia = fields.Date.to_date("2026-10-17")
        self.assertEqual(Relatorio._gz_pacote_nomes(self.coop1, dia, dia + timedelta(days=6)),
                         ("Relatorio_COOPERA_Teste_17-10_a_23-10",
                          "COOPERA_Teste_17-10-2026_a_23-10-2026.zip"))
        # FR9 (dono, 24/10): o convênio cortado em 35 caracteres, sem acento nem caractere inválido
        self.coop1.name = "COOPERA - COOPERATIVA PIONEIRA DE ELETRIFICAÇÃO"
        self.assertEqual(Relatorio._gz_pacote_nomes(self.coop1, dia, dia + timedelta(days=6))[1],
                         "COOPERA_-_COOPERATIVA_PIONEIRA_DE_E_17-10-2026_a_23-10-2026.zip")

    def test_pacote_segue_as_regras_da_exportacao(self):
        html = self.url_open(REL).text
        token = self._csrf(html)
        # só POST, com o token
        self.assertNotEqual(self.url_open(PACOTE + "?periodo=7").status_code, 200)
        with mute_logger("odoo.http"):
            self.assertEqual(self.url_open(PACOTE, data={"periodo": "7"}).status_code, 400)
        # a outra unidade: só o convênio DELA (o da unidade 1 forjado no formulário não vale)
        recep2 = self.recep[self.u2.id]
        self._entrar(recep2)
        token2 = self._csrf(self.url_open(REL).text)
        resposta = self.url_open(PACOTE, data={"csrf_token": token2, "periodo": "7",
                                               "convenio": str(self.coop1.id)})
        self.assertNotIn("Rita Relatório Souza", resposta.content.decode("latin-1"))
        if "zip" in resposta.headers.get("Content-Type", ""):
            pacote = zipfile.ZipFile(io.BytesIO(resposta.content))
            self.assertFalse([n for n in pacote.namelist() if "Rita" in n or "COOPERA" in n])
        # quem não é da área: nada sai (o 404 neutro, ou a recusa do token de outra sessão)
        portal = self.portal_sem_grupo
        self.authenticate(portal.login, senha(portal))
        with mute_logger("odoo.http"):
            resposta = self.url_open(PACOTE, data={"csrf_token": token, "periodo": "7"},
                                     allow_redirects=False)
        self.assertIn(resposta.status_code, (400, 404))
        self.assertNotIn("zip", resposta.headers.get("Content-Type", ""))
        # o teto por hora
        self._entrar(self.recep1)
        for _vez in range(10):
            self.env["gz.recepcao.log"].with_user(self.recep1)._gz_registrar(
                "exportou_pacote", empresa=self.u1)
        resposta = self._pacote()
        self.assertEqual(resposta.status_code, 429)
        self.assertNotIn("zip", resposta.headers["Content-Type"])

    # ── 3. o CPF e o celular inteiros em toda a área (dono, 24/10 09:18) ──────
    def test_cpf_e_celular_sem_mascara_na_ficha_em_todas_as_abas(self):
        dados = self.dados[self.u1.id]
        # (o Concluído não abre a ficha pela área: só a 2ª via)
        for chave in ("conferir_cadastro", "conferir", "documentos", "recepcao", "reassinatura",
                      "ligar"):
            pedido = dados[chave]
            html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
            texto = _texto(html)
            self.assertIn(_cpf_formatado(pedido.cpf), html, chave)
            self.assertIn(_celular_formatado(pedido.celular), texto, chave)
            self.assertNotIn("***.", html, chave)
            self.assertNotIn("****", html, chave)
            for dep in pedido.dependente_ids.filtered(lambda l: l.situacao != "removido"):
                self.assertTrue(len(re.sub(r"\D", "", dep.cpf or "")) == 11)
                self.assertIn("CPF %s" % _cpf_formatado(dep.cpf), texto, chave)
            aberturas = self._logs("abriu_pedido").filtered(lambda l: l.pedido_id == pedido)
            self.assertEqual(aberturas.mapped("campo"), ["CPF e celular completos"], chave)

    def test_listas_e_busca_sem_mascara_e_o_relatorio_mascarado(self):
        dados = self.dados[self.u1.id]
        ligar = dados["ligar"]
        html = self.url_open(AREA + "?aba=ligar").text
        self.assertIn(_celular_formatado(ligar._gz_destino_whatsapp()), _texto(html))
        self.assertNotIn("****", html)
        cad = dados["conferir_cadastro"]
        busca = self._post(AREA + "/buscar", {"q": _cpf_formatado(cad.cpf)}).text
        self.assertIn(_cpf_formatado(cad.cpf), busca)
        self.assertNotIn("***.", busca)
        # política única de máscara (27/10/2026): a TELA do relatório também é da equipe —
        # inteiro (e, por O10 — dono, 08/11 22:19 —, o PDF e o pacote também: test_r2_relatorio)
        rel = self.url_open(REL).text
        self.assertIn(_cpf_formatado(self.rita.vat), rel)
        digitos = re.sub(r"\D", "", self.rita.vat)
        self.assertNotIn("***.%s.%s-**" % (digitos[3:6], digitos[6:9]), rel)


# ── 5. o código pelos dois canais no Contrato de Dependentes ────────────────
@tagged("post_install", "-at_install", "gz_up_fr6", "gz_portal_recepcao")
class TestFR6CodigoNosDoisCanais(_M2, HttpCase):

    # os ajudantes do Contrato de Dependentes (r2): o formulário e o envio
    _como_recepcionista = r2.TestR2ContratoDependentes._como_recepcionista
    _dados = r2.TestR2ContratoDependentes._dados
    _enviar = r2.TestR2ContratoDependentes._enviar

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        self.unidade.write({"gz_rc_ligada": True, "gz_adesao_nome_unidade": "Convsul Teste"})
        self.recep = new_test_user(
            self.env, login="rc_fr6_codigo", name="Rosana Dois Canais",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self._como_recepcionista()

    def _assinar_pelo_link(self, pedido, final_celular):
        """A PESSOA abre o link que chegou no WhatsApp dela, pede o código e assina. Devolve os
        e-mails do código que saíram nesse pedido."""
        self._rodar_fila()                      # o "recebido" com o link pessoal
        textos = [t for f, t in self.enviados if "/adesao/r/" in t
                  and re.sub(r"\D", "", f).endswith(final_celular)]
        self.assertTrue(textos, "o link de assinatura não chegou ao celular")
        link = re.search(r"/adesao/r/\S+", textos[-1]).group(0).rstrip(".")
        self.opener.cookies.clear()
        self.authenticate(None, None)
        self.opener.headers["User-Agent"] = CELULAR_DA_PESSOA
        self.url_open(link)
        self.assertTrue(self._rpc("/adesao/api/pedido/assinar")["ok"])
        self.assertTrue(self._assinar().get("codigo"))
        Mail = self.env["mail.mail"].sudo()
        antes = Mail.search([]).ids
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo_enviar")["ok"])
        codigo = self._codigo()
        emails = Mail.search([("id", "not in", antes)]).filtered(lambda m: codigo in (
            m.body_html or ""))
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo", codigo=codigo)["ok"])
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        pedido.invalidate_recordset()
        return codigo, emails

    def test_cpf_novo_codigo_no_whatsapp_e_no_email_digitados(self):
        resposta = self._enviar(self._dados(email="carlos.balcao@exemplo.com.br", sem_email="",
                                            motivo_email=""))
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", "39053344705")], order="id desc", limit=1)
        self.assertEqual(pedido.tipo, "cadastro")
        codigo, emails = self._assinar_pelo_link(pedido, "991234567")
        self.assertTrue([t for f, t in self.enviados if codigo in t
                         and re.sub(r"\D", "", f).endswith("991234567")],
                        "o código não foi pelo WhatsApp do celular digitado")
        self.assertEqual(emails.mapped("email_to"), ["carlos.balcao@exemplo.com.br"])
        self.assertTrue(pedido.codigo_email_ok)
        self.assertTrue(pedido.codigo_whatsapp_ok)
        termo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        self.assertTrue(termo)
        # a prova da assinatura diz os dois canais (FW2: "codigo_whatsapp_email")
        signatario = termo.request_id.signatario_ids.filtered(lambda s: s.state == "assinado")
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_whatsapp_email")

    def test_cpf_com_cadastro_codigo_nos_canais_do_cadastro(self):
        # obra 0811 (R-SEG p2): arranjo pelo caminho do servidor (a trava do contato do titular)
        contato_de_teste(self.titular, email="titular.cadastro@exemplo.com.br")
        final = re.sub(r"\D", "", self.titular.phone)[-9:]
        dados = self._dados(cpf=self.titular.vat, celular=self.titular.phone,
                            email="digitado.balcao@exemplo.com.br", sem_email="", motivo_email="")
        resposta = self._enviar(dados, fotos=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            [("titular_id", "=", self.titular.id)], order="id desc", limit=1)
        self.assertEqual(pedido.tipo, "inclusao")
        codigo, emails = self._assinar_pelo_link(pedido, final)
        self.assertTrue([t for f, t in self.enviados if codigo in t
                         and re.sub(r"\D", "", f).endswith(final)])
        self.assertEqual(emails.mapped("email_to"), ["titular.cadastro@exemplo.com.br"])
        self.assertNotIn("digitado.balcao", " ".join(emails.mapped("email_to")))

    def test_textos_da_tela_dizem_whatsapp_e_email(self):
        html = self.url_open(NOVO).text
        texto = _texto(html)
        # obra 0811 (D-V9): o passo 3 diz que o termo vai pelo WhatsApp e o MESMO código pelo
        # e-mail, e que o associado abre um ou outro
        self.assertIn("O termo vai pelo WhatsApp e o mesmo código vai também pelo e-mail.", texto)
        self.assertIn("O associado pode abrir um ou outro", texto)
        self.assertIn("Enviar pelo WhatsApp e e-mail", texto)
        js = self.url_open("/gz_portal_recepcao/static/src/js/contrato_dependentes.js").text
        self.assertIn("pode abrir um ou outro", js)
        resposta = self._enviar()
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", "39053344705")], order="id desc", limit=1)
        acompanhar = self.url_open(AREA + "/contrato/%d" % pedido.id).text
        self.assertEqual(resposta.status_code, 303)
        self.assertIn("digita o código (chega por WhatsApp e e-mail) e assina", _texto(acompanhar))


# ── 2a e 4. no navegador: a linha do relatório e arrastar a foto ─────────────
RELATORIO = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const visualizar = document.querySelector("[data-gz-visualizar]");
        if (!visualizar || visualizar.textContent.trim() !== "Visualizar") { falhas.push("sem Visualizar"); }
        // obra 0811 (CD-V3 Q1): o "Visualizar" é de contorno (o laranja do "Novo Contrato" é da casca)
        if (!visualizar.classList.contains("gz-btn-contorno")) { falhas.push("Visualizar não é de contorno"); }
        const linha = visualizar.closest(".gz-rel-linha");
        if (!linha || !linha.querySelector('input[name="periodo"]')) { falhas.push("Visualizar fora da linha dos períodos"); }
        // obra 0811 (D-V1): com o menu lateral, o conteúdo a 1280 px tem ~970 px — o pedido da FR6
        // (Visualizar na linha dos chips do período) vale no período escolhido; no "Intervalo" as
        // datas entram na mesma linha e o botão pode descer
        if (window.innerWidth >= 1000) {
            const chip = linha.querySelector(".gz-chip").getBoundingClientRect();
            const b = visualizar.getBoundingClientRect();
            if (Math.abs(b.top + b.height / 2 - (chip.top + chip.height / 2)) > 12) {
                falhas.push("no computador, Visualizar não ficou na mesma linha dos chips");
            }
        }
        document.querySelector('input[name="periodo"][value="intervalo"]').closest("label").click();
        const de = document.getElementById("gz-rde");
        if (getComputedStyle(de).display === "none" || !linha.contains(de)) { falhas.push("datas fora da linha"); }
        for (const botao of document.querySelectorAll("[data-gz-exportar]")) {
            if (botao.getBoundingClientRect().right > document.documentElement.clientWidth + 1) {
                falhas.push("botão de exportar sai da tela");
            }
        }
        const texto = document.body.textContent;
        for (const esperado of ["Baixar relatório em PDF", "Baixar pacote (relatório + contratos em PDF)"]) {
            if (!texto.includes(esperado)) { falhas.push("sem: " + esperado); }
        }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

ARRASTAR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        await esperar(() => {
            const i = document.querySelector(".gz-visor-painel:not([hidden]) img");
            return i && i.complete && i.naturalWidth > 0;
        });
        const visor = document.querySelector(".gz-visor");
        const painel = () => document.querySelector(".gz-visor-painel:not([hidden])");
        const giro = () => painel().querySelector(".gz-visor-giro");
        const tipo = "__TIPO__";
        let id = 10;
        const ponto = (nome, x, y, botoes) => visor.dispatchEvent(new PointerEvent(nome, {
            bubbles: true, cancelable: true, pointerId: id, pointerType: tipo, isPrimary: true,
            button: 0, buttons: botoes, clientX: x, clientY: y}));
        const centro = () => { const r = visor.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };
        const arrastar = (dx, dy, meio) => {
            id += 1;
            const [x, y] = centro();
            ponto("pointerdown", x, y, 1);
            ponto("pointermove", x + dx / 2, y + dy / 2, 1);
            if (meio) { meio(); }
            ponto("pointermove", x + dx, y + dy, 1);
            ponto("pointerup", x + dx, y + dy, 0);
        };
        const desloc = () => {
            const m = /translate\((-?\d+)px, (-?\d+)px\)/.exec(giro().style.transform || "");
            return m ? [parseInt(m[1], 10), parseInt(m[2], 10)] : [0, 0];
        };
        // sem zoom: nada de mãozinha, nada se mexe (o dedo rola a página)
        arrastar(30, 20);
        if (desloc()[0] || desloc()[1]) { falhas.push("arrastou sem zoom"); }
        if (getComputedStyle(painel()).cursor === "grab") { falhas.push("mãozinha sem zoom"); }
        // com zoom: a mãozinha e o arrasto
        document.querySelector('[data-gz-zoom="1"]').click();
        document.querySelector('[data-gz-zoom="1"]').click();
        if (!visor.classList.contains("gz-visor-zoom")) { falhas.push("o visor não marcou o zoom"); }
        if (getComputedStyle(painel()).cursor !== "grab") { falhas.push("sem a mãozinha (grab) com zoom"); }
        if (getComputedStyle(painel()).touchAction !== "none") { falhas.push("o dedo rolaria a página em vez de arrastar"); }
        let durante = "";
        arrastar(20, 12, () => { durante = getComputedStyle(painel()).cursor; });
        if (durante !== "grabbing") { falhas.push("sem a mão fechada (grabbing) arrastando: " + durante); }
        if (visor.classList.contains("gz-visor-arrastando")) { falhas.push("ficou arrastando depois de soltar"); }
        let [dx, dy] = desloc();
        if (dx !== 20 || dy !== 12) { falhas.push("não arrastou: " + giro().style.transform); }
        if (!/scale\(1\.4\)/.test(giro().style.transform)) { falhas.push("perdeu o zoom: " + giro().style.transform); }
        // a foto não some: o arrasto tem limite
        arrastar(5000, 5000);
        [dx, dy] = desloc();
        const img = giro().querySelector("img");
        if (dx > img.offsetWidth * 1.4 / 2 + 1 || dy > img.offsetHeight * 1.4 / 2 + 1) { falhas.push("arrastou para fora: " + dx + "," + dy); }
        // girar continua
        document.querySelector("[data-gz-girar]").click();
        if (!/rotate\(90deg\)/.test(giro().style.transform)) { falhas.push("girar parou: " + giro().style.transform); }
        // zerar o zoom centraliza
        document.querySelector('[data-gz-zoom="-1"]').click();
        document.querySelector('[data-gz-zoom="-1"]').click();
        if (desloc()[0] || desloc()[1] || visor.classList.contains("gz-visor-zoom")) {
            falhas.push("zoom 1 não centralizou: " + giro().style.transform);
        }
        // Ctrl + roda amplia (a roda sozinha não)
        visor.dispatchEvent(new WheelEvent("wheel", { deltaY: -100, bubbles: true, cancelable: true }));
        if (/scale\(1\.2\)/.test(giro().style.transform)) { falhas.push("a roda sozinha ampliou"); }
        visor.dispatchEvent(new WheelEvent("wheel", { deltaY: -100, ctrlKey: true, bubbles: true, cancelable: true }));
        if (!/scale\(1\.2\)/.test(giro().style.transform)) { falhas.push("Ctrl + roda não ampliou: " + giro().style.transform); }
        // trocar de foto volta ao centro
        arrastar(10, 8);
        if (!desloc()[0]) { falhas.push("não arrastou antes de trocar"); }
        document.querySelector('[data-gz-foto="foto_documento"]').click();
        await esperar(() => painel().getAttribute("data-gz-painel") === "foto_documento");
        if (!/translate\(0px, 0px\) scale\(1\) rotate\(0deg\)/.test(giro().style.transform)) {
            falhas.push("trocar de foto não centralizou: " + giro().style.transform);
        }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasFR6(CenarioRecepcao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def _rodar(self, tipo):
        recep = self.recep[self.u1.id]
        cad = self.dados[self.u1.id]["conferir_cadastro"]
        self.browser_js(AREA + "/pedido/%d" % cad.id, ARRASTAR.replace("__TIPO__", tipo),
                        login=recep.login, timeout=120)
        self.browser_js(REL + "?periodo=30", RELATORIO, login=recep.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr6", "gz_portal_recepcao")
class TestFR6TelasCelular(_TelasFR6, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_fr6_no_celular(self):
        self._rodar("touch")


@tagged("post_install", "-at_install", "gz_up_fr6", "gz_portal_recepcao")
class TestFR6TelasComputador(_TelasFR6, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_fr6_no_computador(self):
        self._rodar("mouse")
