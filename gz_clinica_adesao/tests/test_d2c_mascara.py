# -*- coding: utf-8 -*-
"""FD2c (entrega 1710d, 17/10/2026): as reauditorias da tag `d3`.

* **A máscara conciliada** (decisões 1–4 e 9 da "Rodada FD2c"): UMA tabela com os 39 textos do
  auditor funcional (`aud_func/d3/mascara.py`, D3-M1) e os padrões dos dois relatórios de segurança
  (d1: M01–M34, a descrição e o assunto; d3: H01–H18, D3-1 e D3-4), cada texto marcado "fica" (o que
  a recepção precisa ler) ou "some" (o que não pode sobrar). Dois desvios da lista do auditor
  funcional, por decisão do coordenador (4): "1234 - 1001" (o fixo sem DDD) e o CEP continuam
  mascarados. Fora da tabela: H11 "48,99988,7766" e H12 "48 99988:7766" (separadores forçados, INFO
  aceito na reauditoria).
* **D3-2** (assinatura com caractere não ASCII dava 500), **D3-3** (corpo de mensagem que foi ao
  cliente aparecia como "Anotação"), **D3-B2** ("Aviso à equipe" só com destinatários internos;
  "Registro" para a nota do sistema sem destinatário; "Sistema: Nota" fora), **D3-B3** (sem as
  marcas `*`/`/` do `html2plaintext`) e **D3-1 na lista** (contato com e-mail com dígitos).

Vermelhos contra a tag `d3`: todos os `test_d2c_*` (o `test_guarda_*` só confere a tabela).

FD2d (confirmação da `d4`, D4-1): o número grudado depois de "/" — linhas B01–B10 da tabela e o
`test_d2d_*`; vermelhos contra a tag `d4`.
"""
import re
from datetime import timedelta

from markupsafe import Markup

from odoo import Command, fields
from odoo.tests import HttpCase, TransactionCase, tagged

from .test_adesao import _Base
from .test_d2_auditorias import _AuxD2

T, H = "texto", "html"
#: (id, origem, função, entrada, o que FICA legível, o que SOME)
TABELA = [
    # ── auditor funcional, reauditoria d3 (aud_func/d3/mascara.py) ──────────────────────────
    ("F01", "funcional", T, "Retorno 17/10/2026 às 14:30", ["17/10/2026", "14:30"], []),
    ("F02", "funcional", T, "Cliente vai mandar os documentos segunda 20/10", ["segunda 20/10"], []),
    ("F03", "funcional", T, "Ligar segunda 20/10 às 14h30", ["20/10", "14h30"], []),
    ("F04", "funcional", T, "Plano R$ 36,90 + dependente R$ 18,00 = R$ 54,90",
     ["R$ 36,90", "R$ 18,00", "R$ 54,90"], []),
    ("F05", "funcional", T, "Valor anual R$ 1.234,56", ["R$ 1.234,56"], []),
    ("F06", "funcional", T, "Pedido AUT/2026/00023, termo TADES/2026/0001 e TINCL/2026/0004",
     ["AUT/2026/00023", "TADES/2026/0001", "TINCL/2026/0004"], []),
    ("F07", "funcional", T, "Endereço: Rua Henrique Lage, 1234, apto 302, Centro, Cocal do Sul",
     ["Rua Henrique Lage, 1234, apto 302"], []),
    ("F08", "funcional", T, "Mora na Rua das Flores, 1500/1203, bloco B", ["1500/1203"], []),
    # decisão 4: o fixo sem DDD ("1234 - 1001", 4+4 dígitos) continua mascarado — privacidade primeiro
    ("F09", "funcional", T, "Rua Sete de Setembro 1234 - 1001", ["Rua Sete de Setembro"], ["1001"]),
    ("F10", "funcional", T, "Av. Centenário 3456 sala 1201, Criciúma", ["3456 sala 1201"], []),
    ("F11", "funcional", T, "Rodovia SC-445, km 12, nº 2500", ["SC-445", "km 12", "2500"], []),
    # decisão 4: o CEP continua mascarado (decisão 12 da d1)
    ("F12", "funcional", T, "CEP 88845-000", ["CEP"], ["88845"]),
    ("F13", "funcional", T, "Atendimento das 8h às 18h, retorno 20/10 14:30",
     ["8h às 18h", "20/10 14:30"], []),
    ("F14", "funcional", T, "Tentativas: 17/10 18/10 20/10", ["17/10 18/10 20/10"], []),
    ("F15", "funcional", T, "Ligou 17/10, 18/10 e 20/10", ["17/10, 18/10 e 20/10"], []),
    ("F16", "funcional", T, "Data de nascimento do filho 05/03/2015", ["05/03/2015"], []),
    ("F17", "funcional", T, "Vencimento 17-10-2026", ["17-10-2026"], []),
    ("F18", "funcional", T, "Assinou em 17.10.2026", ["17.10.2026"], []),
    ("F19", "funcional", T, "Falar com a Dra.Marta/recepção amanhã", ["Dra.Marta/recepção"], []),
    ("F20", "funcional", T, "Mandar doc.pessoal/RG da filha", ["doc.pessoal/RG"], []),
    ("F21", "funcional", T, "e/ou ligar seg/qua/sex", ["e/ou", "seg/qua/sex"], []),
    ("F22", "funcional", T, "Apto B12, bloco D2", ["Apto B12", "D2"], []),
    ("F23", "funcional", T, "2 dependentes, 3 mensalidades de 36,90",
     ["2 dependentes, 3 mensalidades de 36,90"], []),
    ("F24", "funcional", T, "Protocolo ASS/2026/00001", ["ASS/2026/00001"], []),
    ("F25", "funcional", T, "CPF 529.982.247-25", ["CPF"], ["529", "247-25"]),
    ("F26", "funcional", T, "CPF52998224725 do titular", ["do titular"], ["52998224725", "2247"]),
    ("F27", "funcional", T, "Liguei para (48) 99697-2759", ["Liguei para"], ["99697", "2759"]),
    ("F28", "funcional", T, "Zap +55 48 9 9697 2759", ["Zap"], ["9697", "2759"]),
    ("F29", "funcional", T, "fixo 3434-5566", ["fixo"], ["3434", "5566"]),
    ("F30", "funcional", T, "retorno 20/10 no 48 99697-2759", ["retorno 20/10 no"], ["99697"]),
    ("F31", "funcional", T, "retorno 20/10 (48) 99697-2759", ["retorno 20/10"], ["99697"]),
    ("F32", "funcional", T, "ligar 14:30 48 99697-2759", ["ligar 14:30"], ["99697"]),
    ("F33", "funcional", T, "e-mail joana.prado@gmail.com", ["e-mail"], ["joana", "gmail"]),
    ("F34", "funcional", T, "link https://convsul.com.br/adesao/r/12/TOKEN", ["link"], ["TOKEN", "convsul"]),
    ("F35", "funcional", T, "link convsul.com.br/adesao/r/12/TOKEN", ["link"], ["TOKEN", "convsul"]),
    ("F36", "funcional", T, "caminho /adesao/r/12/TOKEN", ["caminho"], ["TOKEN"]),
    ("F37", "funcional", T, "wa.me/5548996972759", [], ["5548", "wa.me"]),
    ("F38", "funcional", T, "CNPJ 12.345.678/0001-90", ["CNPJ"], ["345", "0001"]),
    ("F39", "funcional", T, "telefone 48 99697‑2759 (NBSP e hífen Unicode)", ["telefone"],
     ["99697"]),
    # o HTML do chatter (decisão 1; D3-B3 e o "<em>20/10</em>" do D3-M1)
    ("F40", "funcional", H, "<p>Retorno <b>segunda 20/10</b> às <em>14:30</em>; R$&nbsp;36,90; "
                            "<a href='https://x.test/?t=1'>link</a></p>",
     ["Retorno segunda 20/10 às 14:30", "36,90", "link [link]"], ["*", "/14", "x.test", "t=1"]),
    ("F41", "funcional", H, "<p>retorno <em>20/10</em></p>", ["retorno 20/10"], ["[link]", "/20/"]),
    ("F42", "funcional", H, "<p><b>Ligar</b> amanhã cedo</p>", ["Ligar amanhã cedo"], ["*"]),
    ("F43", "funcional", H, "<p>Linha 1</p><p>Linha 2<br>Linha 3</p>", ["Linha 1\nLinha 2\nLinha 3"], []),
    # ── segurança, auditoria da d1 (test_d1_03: corpo de nota de pessoa) ───────────────────────
    ("M01", "seguranca_d1", H, "<p>M01: +55 (48) 99988-7766</p>", ["M01:"], ["99988", "7766"]),
    ("M02", "seguranca_d1", H, "<p>M02: 48 9 9988-7766</p>", ["M02:"], ["9988", "7766"]),
    ("M03", "seguranca_d1", H, "<p>M03: 5548999887766</p>", ["M03:"], ["99988"]),
    ("M04", "seguranca_d1", H, "<p>M04: (48)99988-7766</p>", ["M04:"], ["99988", "7766"]),
    ("M05", "seguranca_d1", H, "<p>M05: 48 99988 7766</p>", ["M05:"], ["99988", "7766"]),
    ("M06", "seguranca_d1", H, "<p>M06: 48&nbsp;99988&nbsp;7766</p>", ["M06:"], ["99988", "7766"]),
    ("M07", "seguranca_d1", H, "<p>M07: 48 99988–7766</p>", ["M07:"], ["99988", "7766"]),
    ("M08", "seguranca_d1", H, "<p>M08: 48.99988.7766</p>", ["M08:"], ["99988", "7766"]),
    ("M09", "seguranca_d1", H, "<p>M09: (48) 99988 - 7766</p>", ["M09:"], ["99988", "7766"]),
    ("M10", "seguranca_d1", H, "<p>M10: 48 99988—7766</p>", ["M10:"], ["99988", "7766"]),
    ("M11", "seguranca_d1", H, "<p>M11: +55 48 9 9988 7766</p>", ["M11:"], ["9988", "7766"]),
    ("M12", "seguranca_d1", H, "<p>M12: 48-99988-7766</p>", ["M12:"], ["99988", "7766"]),
    ("M13", "seguranca_d1", H, "<p>M13: 4899988<b>7766</b></p>", ["M13:"], ["99988", "7766", "*"]),
    ("M14", "seguranca_d1", H, "<p>M14: 48 99988‑7766</p>", ["M14:"], ["99988", "7766"]),
    ("M16", "seguranca_d1", H, "<p>M16: 529.982.247-25</p>", ["M16:"], ["982", "247"]),
    ("M17", "seguranca_d1", H, "<p>M17: 52998224725</p>", ["M17:"], ["52998"]),
    ("M18", "seguranca_d1", H, "<p>M18: 529 982 247 25</p>", ["M18:"], ["982", "247"]),
    ("M19", "seguranca_d1", H, "<p>M19: 529.982.247 - 25</p>", ["M19:"], ["982", "247"]),
    ("M21", "seguranca_d1", H, "<p>M21: CPF:529982247-25</p>", ["M21: CPF:"], ["529982"]),
    ("M22", "seguranca_d1", H, "<p>M22: joana.vaza@exemplo.com</p>", ["M22:"], ["joana", "exemplo"]),
    ("M23", "seguranca_d1", H, '<p>M23: <a href="mailto:joana.vaza2@exemplo.com">fale comigo</a></p>',
     ["fale comigo [link]"], ["joana.vaza2", "mailto"]),
    ("M25", "seguranca_d1", H, '<p>M25: <a href="https://convsul.test/gz/sign/TOKSIGN1">'
                               'https://convsul.test/gz/sign/TOKSIGN1</a></p>', ["M25: [link]"], ["TOK", "convsul"]),
    ("M26", "seguranca_d1", H, "<p>M26: convsul.test/adesao/r/12/TOKADES2</p>", ["M26: [link]"], ["TOK"]),
    ("M27", "seguranca_d1", H, "<p>M27: /adesao/r/13/TOKREL3</p>", ["M27: [link]"], ["TOK"]),
    ("M28", "seguranca_d1", H, '<p>M28: <a href="https://convsul.test/gz/sign/TOKSIGN4">'
                               'convsul.test/gz/sign/TOKSIGN4</a></p>', ["M28: [link]"], ["TOK"]),
    ("M29", "seguranca_d1", H, "<p>M29: wa.me/5548999887766</p>", ["M29: [link]"], ["wa.me", "5548"]),
    ("M30", "seguranca_d1", H, "<p>M30: convsul.com.br/gz/sign/TOKBR5</p>", ["M30: [link]"], ["TOK"]),
    ("M31", "seguranca_d1", H, "<p>M31: HTTPS://CONVSUL.TEST/GZ/SIGN/TOKUP6</p>", ["M31: [link]"], ["TOK"]),
    ("M32", "seguranca_d1", H, '<p>M32: <img src="https://convsul.test/i/TOKIMG7.png" alt="TOKALT7"></p>',
     ["M32:"], ["TOK", "convsul"]),
    ("M33", "seguranca_d1", H, "<p>M33: RG 1.234.567</p>", ["RG 1.234.567"], []),    # decisão 12 da d1
    ("M34", "seguranca_d1", H, "<p>M34: pedido AUT/2026/00023 de 17/10/2026 às 18:37</p>",
     ["pedido AUT/2026/00023 de 17/10/2026 às 18:37"], []),
    ("D1-4", "seguranca_d1", H, "<p>D1 Telefone 48&nbsp;99697&nbsp;2759 · D2 48 99697–2759 · D3 "
                                "site.test/f/TOKDESC3 · D4 desc.vaza@exemplo.com</p>",
     ["D1 Telefone ••• · D2 ••• · D3 [link] · D4 •••"], ["99697", "TOK", "desc.vaza"]),
    ("X3", "seguranca_d1", T, "X3 seu link convsul.test/gz/sign/TOKSUBJ3", ["X3 seu link [link]"], ["TOK"]),
    # ── segurança, reauditoria da d3 (test_d3_07; D3-1 e D3-4) ─────────────────────────────────
    ("H01", "seguranca_d3", H, "<p>H01: joao1985@gmail.com</p>", ["H01:"], ["joao1985", "gmail"]),
    ("H02", "seguranca_d3", H, "<p>H02: ana12@exemplo.com</p>", ["H02:"], ["ana12", "exemplo"]),
    ("H03", "seguranca_d3", H, "<p>H03: maria.silva12@gmail.com</p>", ["H03:"], ["silva12", "gmail"]),
    ("H04", "seguranca_d3", H, "<p>H04: kamila2@convsul.com.br</p>", ["H04:"], ["kamila2", "convsul"]),
    ("H05", "seguranca_d3", H, "<p>H05: convsul.com.br:8069/gz/sign/TOKPORT</p>", ["H05: [link]"],
     ["TOK", "8069"]),
    ("H06", "seguranca_d3", H, "<p>H06: localhost:8069/gz/sign/TOKLH</p>", ["H06: [link]"], ["TOK"]),
    ("H07", "seguranca_d3", H, "<p>H07: 192.168.0.10:8069/gz/sign/TOKIP</p>", ["H07: [link]"],
     ["TOK", "192.168"]),
    ("H08", "seguranca_d3", H, "<p>H08: convsul.com.br?t=TOKQRY</p>", ["H08: [link]"], ["TOK"]),
    ("H09", "seguranca_d3", H, "<p>H09: /ab12/TOKSEG</p>", ["H09: [link]"], ["TOK"]),
    ("H10", "seguranca_d3", H, "<p>H10: convsul/adesao/r/1/TOKNODOT</p>", ["H10: [link]"], ["TOK"]),
    ("H13", "seguranca_d3", H, "<p>H13: (48) 99988 - 7766</p>", ["H13:"], ["99988", "7766"]),
    ("H14", "seguranca_d3", H, "<p>H14: 48&nbsp;99988&nbsp;7766</p>", ["H14:"], ["99988", "7766"]),
    ("H15", "seguranca_d3", H, "<p>H15: AUT/2026/00023 em 17/10/2026 às 18:37</p>",
     ["AUT/2026/00023 em 17/10/2026 às 18:37"], []),
    ("H16", "seguranca_d3", H, "<p>H16: Ligar 18:37 no 48 9 9988-7766</p>", ["Ligar 18:37 no"], ["9988"]),
    ("H17", "seguranca_d3", H, "<p>H17: <em>48</em>99988<em>7766</em></p>", ["H17:"], ["99988", "7766"]),
    ("H18", "seguranca_d3", H, "<p>H18: CPF 529.982.247-25 e RG 1.234.567</p>", ["RG 1.234.567"],
     ["982", "247"]),
    # ── segurança, confirmação da d4 (test_d4_01; D4-1: número grudado depois de "/") ───────────
    ("B01", "seguranca_d4", T, "Fones: 3434-5566/99988-7766", ["Fones:"], ["3434", "99988", "7766"]),
    ("B02", "seguranca_d4", T, "48 99988-7766/99977-6655", [], ["99988", "99977", "6655"]),
    ("B03", "seguranca_d4", T, "48999887766/48996970000", [], ["48999", "48996"]),
    ("B04", "seguranca_d4", H, "<p>3434-5566/<b>99988-7766</b></p>", [], ["3434", "99988", "7766"]),
    ("B05", "seguranca_d4", T, "Telefone: 48 3434-5566/48999887766", ["Telefone:"], ["3434", "48999"]),
    ("B06", "seguranca_d4", T, "CPF 52998224725/11144477735", ["CPF"], ["52998", "11144477735", "4447"]),
    ("B07", "seguranca_d4", T, "Marta 3434-5566/99988-1122", ["Marta"], ["99988", "1122"]),
    ("B08", "seguranca_d4", H, "<p>48999887766/48996971234</p>", [], ["48999", "48996971234"]),
    ("B09", "seguranca_d4", T, "17/10/48999887766", ["17/10/"], ["48999"]),
    ("B10", "seguranca_d4", T, "Rua das Flores, 1500/1203; retorno 20/10 e 17/10/2026; tentativas 17/10 18/10 20/10",
     ["1500/1203", "retorno 20/10 e 17/10/2026", "17/10 18/10 20/10"], []),
    # ── as regras de link da decisão 3, nas bordas ───────────────────────────────────────────
    ("L01", "decisao_3", T, "token aZ3kQ9mP2xL7vN4bR8tY1wE no fim", ["token [link] no fim"], ["aZ3kQ9"]),
    ("L02", "decisao_3", T, "servidor convsul.com.br:8069", ["servidor [link]"], ["8069"]),
    ("L03", "decisao_3", T, "site.test/f/TOKDESC3", ["[link]"], ["TOK"]),
    ("L04", "decisao_3", T, "Horário:10/11 e das 18:30/19:00", ["Horário:10/11", "18:30/19:00"], []),
    ("L05", "decisao_3", T, "Kamila — recepção D1 (página de termos)",
     ["Kamila — recepção D1 (página de termos)"], []),
    ("L06", "decisao_3", T, "convsul.com.br sem caminho", ["convsul.com.br sem caminho"], []),
    ("L07", "decisao_3", T, "a data /20/10/ no texto", ["/20/10/"], []),
    ("L08", "decisao_3", T, "e-mail:joao1985@gmail.com.", ["e-mail:"], ["joao1985"]),
]


def _aplicar(funcao, entrada):
    from odoo.addons.gz_clinica_adesao.models.higiene import texto_do_html, texto_seguro
    saida = texto_do_html(entrada) if funcao == H else texto_seguro(entrada)
    # o NBSP de um texto que não precisou de máscara volta como foi escrito: compara-se o legível
    return saida.replace(" ", " ")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD2cMascaraTabela(TransactionCase):
    """Decisão 9: uma tabela só, "fica" × "some"."""

    def test_d2c_tabela_fica(self):
        for chave, origem, funcao, entrada, fica, _some in TABELA:
            if not fica:
                continue
            with self.subTest(chave=chave, origem=origem):
                saida = _aplicar(funcao, entrada)
                for trecho in fica:
                    self.assertIn(trecho, saida, "%s: %r → %r" % (chave, entrada, saida))

    def test_d2c_tabela_some(self):
        for chave, origem, funcao, entrada, _fica, some in TABELA:
            if not some:
                continue
            with self.subTest(chave=chave, origem=origem):
                saida = _aplicar(funcao, entrada)
                for trecho in some:
                    self.assertNotIn(trecho, saida, "%s: %r → %r" % (chave, entrada, saida))

    def test_guarda_tabela_cobre_os_dois_lados(self):
        """Guarda (a própria tabela)."""
        fica = [c for c, _o, _f, _e, f, s in TABELA if f and not s]
        some = [c for c, _o, _f, _e, f, s in TABELA if s]
        self.assertGreaterEqual(len(TABELA), 39 + 30 + 16 + 8)
        self.assertTrue(fica and some)
        self.assertEqual(len({c for c, *_r in TABELA}), len(TABELA), "chaves únicas")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD2cReauditoria(HttpCase, _AuxD2, _Base):
    """D3-1 (no painel e na lista), D3-2, D3-3, D3-B2 e D3-B3 pela rota."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_d2()

    def setUp(self):
        super().setUp()
        self._preparar()

    def test_d2c_d3_1_email_com_digitos_no_painel_e_na_lista(self):
        nota = self.env.ref("mail.mt_note")
        agora = fields.Datetime.now()
        for i, endereco in enumerate(("joao1985@gmail.com", "ana12@exemplo.com", "maria.silva12@gmail.com")):
            self._mensagem(self.l_novo, message_type="comment", subtype_id=nota.id, author_id=self.vera.id,
                           body="<p>E%s: escrever para %s</p>" % (i, endereco),
                           date=agora - timedelta(minutes=10 - i))
        contato = self._lead("Pedido de informação D3", "novo", self.unidade, 1, contact_name="joao1985@gmail.com")
        painel = self._get_notas(self._ref(self.l_novo)).text
        lista = self._parados().text
        for endereco in ("joao1985", "ana12@", "silva12", "@gmail", "@exemplo"):
            self.assertNotIn(endereco, painel)
            self.assertNotIn(endereco, lista)
        self.assertIn("escrever para •••", painel)
        self.assertIn('data-gz-notas="%s"' % self._ref(contato), lista, "premissa: o contato está na lista")
        self.assertNotIn("joao1985", self._get_notas(self._ref(contato)).text)

    def test_d2c_d3_2_assinatura_nao_ascii_e_negada_sem_500(self):
        ref = self._ref(self.l_assinatura)
        carimbo = self._assinatura_do_painel(ref).split(".")[0]
        neutro = self._neutro()
        csrf = self._csrf_atual()
        casos = {"e_agudo": "é" * 64, "emoji": "😀", "nbsp": " " * 64, "maiusculas": "A" * 64,
                 "curta": "0" * 63, "longa": "0" * 65}
        for nome, valor in casos.items():
            with self.subTest(caso=nome):
                resposta = self._post_notas(ref, "NAOASCII-%s" % nome, csrf, assinatura="%s.%s" % (carimbo, valor))
                self.assertEqual((resposta.status_code, resposta.content), (404, neutro))
        self.assertFalse(self.env["mail.message"].sudo().search_count([("body", "ilike", "NAOASCII-")]))
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), len(casos),
                         "cada uma, um Recusado (conta no teto: não dá para repetir sem limite)")

    def test_d2c_d3_3_mensagem_que_foi_ao_cliente_nunca_abre_o_corpo(self):
        lead = self.l_celular
        self.paulo.email = "paulo.cliente@exemplo.com"
        nota = self.env.ref("mail.mt_note")
        raiz = self.env.ref("base.partner_root").id
        antes = int(re.search(r'data-n="(\d+)"', self._linha_ref(self._parados().text, self._ref(lead))).group(1))
        # (a) nota interna da vendedora COM o cliente de destinatário (menção / "Registrar nota" para ele)
        self._mensagem(lead, message_type="comment", subtype_id=nota.id, author_id=self.vera.id,
                       partner_ids=[Command.set(self.paulo.ids)], subject="Proposta",
                       body="<p>CORPONOTACLIENTE assine em convsul.test/adesao/r/1/TOKA</p>")
        # (b) T8 da reauditoria: "Registrar nota" com modelo por usuário interno, modelo para o cliente
        modelo = self.env["mail.template"].sudo().create({
            "name": "Modelo D2c T8", "model_id": self.env["ir.model"]._get_id("crm.lead"),
            "subject": "Assine o seu termo T8", "partner_to": "{{ object.partner_id.id }}",
            "body_html": "<p>CORPOMODELO-T8 <a href=\"https://convsul.test/gz/sign/TOKMOD\">assinar</a></p>"})
        lead.with_user(self.vendedor).with_context(
            allowed_company_ids=(self.unidade | self.unidade_b).ids).message_post_with_source(
            modelo, message_type="comment", subtype_xmlid="mail.mt_note",
            partner_ids=[Command.set(self.paulo.ids)])
        # (c) T7: e-mail a endereço solto (`outgoing_email_to`) do sistema, sem parceiro
        self.p_falta.message_post(body=Markup("<p>CORPOMODELO-T7 convsul.test/adesao/r/7/TOKT7</p>"),
                                  subject="Assine T7", outgoing_email_to="cliente.t7@exemplo.com",
                                  author_id=raiz)
        painel_lead = self._get_notas(self._ref(lead)).text
        painel_pedido = self._get_notas(self._ref(self.p_falta)).text
        textos = [t for _c, t, _q, _ti in self._itens(painel_lead) + self._itens(painel_pedido)]
        self.assertIn("Mensagem enviada: Proposta", textos)
        self.assertIn("Mensagem enviada: Assine o seu termo T8", textos)
        self.assertIn("Mensagem enviada: Assine T7", textos)
        for proibido in ("CORPONOTACLIENTE", "CORPOMODELO", "TOK"):
            self.assertNotIn(proibido, painel_lead + painel_pedido)
        depois = int(re.search(r'data-n="(\d+)"', self._linha_ref(self._parados().text, self._ref(lead))).group(1))
        self.assertEqual(depois, antes, "nota que foi ao cliente não conta como anotação")

    def test_d2c_d3_b2_aviso_registro_e_sistema_vazio(self):
        pedido = self.p_recusado
        raiz = self.env.ref("base.partner_root").id
        pedido.message_post(body="WhatsApp ao associado: Termo recusado — enviado (celular final 0023).",
                            message_type="notification", subtype_xmlid="mail.mt_note", author_id=raiz)
        pedido.message_post(body="O titular recusou o termo TADES/2026/0001. Ligue para a família.",
                            subject="Termo recusado", message_type="notification",
                            subtype_xmlid="mail.mt_comment", author_id=raiz,
                            partner_ids=self.interno.partner_id.ids)
        # "Sistema: Nota" sem conteúdo (lead criado, OdooBot sem corpo, nota de quem não é usuário)
        self._mensagem(self.lead_do_pedido, message_type="notification", body="",
                       subtype_id=self.env.ref("mail.mt_note").id)
        self._mensagem(self.lead_do_pedido, message_type="comment", body="<p>NOTADEFORA de portal</p>",
                       subtype_id=self.env.ref("mail.mt_note").id, author_id=self.portal.partner_id.id)
        itens = self._itens(self._get_notas(self._ref(pedido)).text)
        por_texto = {t: (c, ti) for c, t, _q, ti in itens}
        self.assertEqual(por_texto["WhatsApp ao associado: Termo recusado — enviado (celular final 0023)."],
                         ("registro", "Registro"))
        self.assertEqual(por_texto["Termo recusado: O titular recusou o termo TADES/2026/0001. Ligue para a família."],
                         ("aviso", "Aviso à equipe"))
        self.assertFalse([t for t in por_texto if t in ("Note", "Nota", "registro") or "NOTADEFORA" in t],
                         "sem o 'Sistema: Nota' vazio e sem o corpo de quem não é usuário interno")
        self.assertFalse([c for c, *_r in itens if c == "sistema"])

    def test_d2c_d3_b3_sem_as_marcas_do_html2plaintext(self):
        self._nota_de_pessoa(self.l_novo, "<b>Ligar</b> segunda <em>20/10</em> às <strong>14:30</strong>; "
                                          "valor <i>R$ 36,90</i>, pedido <u>AUT/2026/00001</u>")
        itens = [t for c, t, _q, _ti in self._itens(self._get_notas(self._ref(self.l_novo)).text)
                 if c == "anotacao"]
        self.assertIn("Ligar segunda 20/10 às 14:30; valor R$ 36,90, pedido AUT/2026/00001", itens)

    def test_d2d_numero_depois_da_barra_na_lista_e_nas_notas(self):
        """D4-1: a lista de telefones/CPFs "a/b" sai inteira mascarada — no nome do contato (LISTA e
        painel), nas "Notas do CRM" e no histórico."""
        contato = self._lead("Lead com dois telefones", "novo", self.unidade, 1,
                             contact_name="Marta 3434-5566/99988-1122",
                             description="<p>Fones 48999887766/48996971234</p>")
        self._nota_de_pessoa(contato, "Ligar 3434-5566/<b>99988-7766</b> ou CPF 52998224725/11144477735")
        lista = self._parados().text
        painel = self._get_notas(self._ref(contato)).text
        self.assertIn('data-gz-notas="%s"' % self._ref(contato), lista, "premissa: o contato está na lista")
        # o trecho conta como vazamento só como número ISOLADO (sem dígito colado): o carimbo de hora
        # da página (ex.: 1764025566) trazia "5566" por acaso e o teste falhava conforme o relógio
        for trecho in ("5566", "99988", "1122", "48996971234", "7766", "11144477735", "52998"):
            isolado = re.compile(r"(?<!\d)%s(?!\d)" % trecho)
            self.assertNotRegex(lista, isolado)
            self.assertNotRegex(painel, isolado)
        self.assertIn("Marta •••/•••", lista)
        self.assertIn("Fones •••/•••", painel)
        self.assertIn("Ligar •••/••• ou CPF •••/•••", painel)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_2610i")
class TestPoliticaUnicaDeMascara(TransactionCase):
    """27/10/2026 (dono): uma regra só — inteiro no contrato e nas telas da equipe; mascarado no
    público e para terceiros. Nas telas da equipe, link e token continuam saindo (segurança)."""

    def test_tela_interna_mostra_os_dados_e_tira_link_e_token(self):
        from odoo.addons.gz_clinica_adesao.models.higiene import texto_seguro
        texto = ("Ligar para (48) 99912-5501, e-mail maria.souza@gmail.com, CPF 529.982.247-25, "
                 "CNPJ 12.345.678/0001-90; link https://convsul.com/adesao/r/AbC123xyz456DEF789ghi")
        interno = texto_seguro(texto, None, dados=False)
        for inteiro in ("(48) 99912-5501", "maria.souza@gmail.com", "529.982.247-25",
                        "12.345.678/0001-90"):
            self.assertIn(inteiro, interno)
        self.assertIn("[link]", interno)
        self.assertNotIn("AbC123xyz456DEF789ghi", interno, "o token de assinatura nunca aparece")
        publico = texto_seguro(texto, None)
        for inteiro in ("99912-5501", "maria.souza@gmail.com", "529.982.247-25"):
            self.assertNotIn(inteiro, publico, "o público continua mascarado")
