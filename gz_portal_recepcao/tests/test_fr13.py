# -*- coding: utf-8 -*-
"""FR13 (pedido do dono, 24/10/2026 16:27): o "Meu dia" em texto amigável (plurais, links, partes com
zero omitidas, a frase do dia de envio só no dia) e a pergunta de segunda-feira sobre o relatório à
cooperativa (`gz.recepcao.envio.semana`: por unidade e por semana, só pelo servidor). E o achado de
produção: o prazo para conferir de 999999999 horas virava "prazo vencido" em todos (o prazo do
pedido ficava com o carimbo antigo); agora o prazo fica entre 1 e 720 h e, ao mudar, o prazo dos
pedidos abertos é refeito.

Datas controladas: `res.company._gz_hoje` (a data da UNIDADE, que a regra usa) é trocada pela data
do teste (semanas de 2030, longe da semana real que o cenário já marca como respondida).

Vermelhos contra `entrega-2410f`: o texto, a frase, o modelo, a rota e a recomputação do prazo não
existem; os cartões ainda aparecem."""
import re
from datetime import date, timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged
from odoo.tests.common import JsonRpcException

from .comum import AREA
from .test_fr8 import _FR8

SEGUNDA = date(2030, 1, 7)
TERCA, QUARTA, QUINTA, SEXTA = (SEGUNDA + timedelta(days=n) for n in (1, 2, 3, 4))
SEXTA_ANTES = SEGUNDA - timedelta(days=3)
PROXIMA_SEGUNDA = SEGUNDA + timedelta(days=7)
PERGUNTA = "Você enviou o relatório de novos associados à cooperativa na última sexta-feira?"
ENVIO = "Ah! E hoje é SEXTA-FEIRA, dia de enviar o relatório das inclusões para a cooperativa."


def _texto(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def _bloco(html):
    achado = re.search(r'<section[^>]*class="gz-meu-dia[^"]*"[^>]*>(.*?)</section>', html, re.S)
    return achado.group(1) if achado else ""


class _FR13(_FR8):

    def setUp(self):
        super().setUp()
        self.dia = QUARTA
        teste = self
        self.patch(type(self.env["res.company"]), "_gz_hoje", lambda empresa: teste.dia)
        # sem nada pendente de saída: cada teste liga o que precisa
        for chave in ("conferir", "conferir_cadastro"):
            self.d1[chave].sudo().write({"atrasada": False, "prazo_em": fields.Datetime.now()
                                         + timedelta(days=2)})
        self.d1["ligar"].sudo().write({"aviso_falhou": False})

    def _pagina(self):
        return self.url_open(AREA).text

    def _responder(self, resposta, pagina=AREA):
        return self._post(AREA + "/envio_semana", {"resposta": resposta}, pagina=pagina)

    def _tem_pergunta(self):
        return 'id="gz-dlg-envio"' in self._pagina()


@tagged("post_install", "-at_install", "gz_up_fr13", "gz_portal_recepcao")
class TestFR13MeuDia(_FR13, HttpCase):

    def test_texto_amigavel_com_plurais_e_links(self):
        self.d1["conferir"].sudo().write({"atrasada": True})
        self.d1["ligar"].sudo().write({"aviso_falhou": True})
        html = self._pagina()
        bloco = _bloco(html)
        texto = _texto(bloco)
        # obra 0811 (Q4, dono): a saudação do mockup ("Bom dia, <nome>", na hora da unidade) no
        # título, acima da frase; o "Olá, seja bem-vindo(a)!" saiu
        self.assertRegex(texto, r"(Bom dia|Boa tarde|Boa noite), \w+ ")
        self.assertNotIn("seja bem-vindo", texto)
        # V7 (dono, 10/11): o vencido do "Para conferir" também está no "Ligar" (1 falha + 1 vencido)
        self.assertIn("Alguns contratos precisam de sua atenção: temos "
                      "1 contrato vencido e 2 precisam da sua ligação.", texto)
        self.assertNotIn("gz-dia-cartao", html, "os cartões saíram")
        self.assertRegex(bloco, r'<a href="/recepcao/contratos\?aba=conferir&amp;filtro=vencidos"'
                                r'[^>]*data-gz-dia="vencidos"><b>1 contrato vencido</b></a>')
        self.assertRegex(bloco, r'<a href="/recepcao/contratos\?aba=ligar"[^>]*'
                                r'data-gz-dia="ligar"><b>2 precisam da sua ligação</b></a>')
        self.assertNotIn("papel", texto, "parte com zero não aparece")
        # plural, e a ordem do pedido do dono
        self.d1["conferir_cadastro"].sudo().write({"atrasada": True})
        papel = self.d1["crm"]
        self.env.cr.execute("UPDATE gz_clinica_adesao SET assinatura_papel = TRUE WHERE id = %s",
                            (papel.id,))
        papel.invalidate_recordset()
        texto = _texto(_bloco(self._pagina()))
        self.assertIn("temos 2 contratos vencidos, 3 precisam da sua ligação e 1 aguarda o termo "
                      "assinado em papel.", texto)

    def test_so_uma_parte_e_tudo_em_dia(self):
        self.d1["ligar"].sudo().write({"aviso_falhou": True})
        texto = _texto(_bloco(self._pagina()))
        self.assertIn("Um contrato precisa de sua atenção: temos 1 contrato "
                      "que precisa da sua ligação.", texto)
        self.d1["ligar"].sudo().write({"aviso_falhou": False})
        texto = _texto(_bloco(self._pagina()))
        self.assertIn("Tudo em dia por aqui.", texto)
        self.assertNotIn("temos", texto)

    def test_frase_do_envio_so_no_dia_configurado(self):
        coop = self.d1["coop"]
        self.assertEqual(coop.gz_rc_dia_envio, "4")
        self.dia = SEXTA
        html = self._pagina()
        self.assertIn(ENVIO, _texto(html))
        self.assertRegex(_bloco(html), r'class="gz-bv-envio" data-gz-dia="envio"><a '
                                       r'href="/recepcao/contratos/relatorio"><b>Ah!')
        for outro in (SEGUNDA, QUARTA, QUINTA):
            self.dia = outro
            self.assertNotIn("dia de enviar o relatório", self._pagina(), outro)
        # o dia configurado no convênio, com o nome do dia real
        coop.gz_rc_dia_envio = "2"
        self.dia = QUARTA
        self.assertIn("Ah! E hoje é QUARTA-FEIRA, dia de enviar o relatório das inclusões para a "
                      "cooperativa.", _texto(self._pagina()))
        self.dia = SEXTA
        self.assertNotIn("dia de enviar o relatório", self._pagina())


@tagged("post_install", "-at_install", "gz_up_fr13", "gz_portal_recepcao")
class TestFR13Pergunta(_FR13, HttpCase):

    def _linha(self, unidade=None, dia=SEGUNDA):
        return self.env["gz.recepcao.envio.semana"]._gz_da_semana(unidade or self.u1, dia)

    def test_pergunta_so_na_segunda(self):
        for dia in (SEXTA_ANTES, TERCA, QUARTA, SEXTA):
            self.dia = dia
            self.assertFalse(self._tem_pergunta(), dia)
        self.dia = SEGUNDA
        html = self._pagina()
        self.assertIn('id="gz-dlg-envio"', html)
        self.assertIn(PERGUNTA, html)
        for valor, rotulo in (("sim", "Sim"), ("nao", "Não"),
                              ("nao_havia", "Não havia novos associados")):
            self.assertRegex(html, r'name="resposta" value="%s"[^>]*>%s</button>' % (valor, rotulo))
        # o dia configurado aparece na pergunta
        self.d1["coop"].gz_rc_dia_envio = "3"
        self.assertIn("na última quinta-feira?", self._pagina())

    def test_sim_e_nao_havia_somem_ate_a_proxima_segunda(self):
        for resposta in ("sim", "nao_havia"):
            with self.subTest(resposta=resposta):
                semana = SEGUNDA if resposta == "sim" else PROXIMA_SEGUNDA
                self.dia = semana
                self.assertTrue(self._tem_pergunta())
                resp = self._responder(resposta)
                self.assertEqual(resp.status_code, 303)
                self.assertIn("aviso=envio_respondido", resp.headers.get("Location", ""))
                self.assertFalse(self._tem_pergunta(), "some na hora")
                for dia in (1, 2, 3, 4, 5, 6):
                    self.dia = semana + timedelta(days=dia)
                    self.assertFalse(self._tem_pergunta(), self.dia)
                linha = self._linha(dia=semana)
                self.assertEqual(linha.resposta, resposta)
                self.assertEqual(linha.respondido_por_id, self.recep1)
                self.assertTrue(linha.respondido_em)
        self.dia = PROXIMA_SEGUNDA + timedelta(days=7)
        self.assertTrue(self._tem_pergunta(), "volta na segunda seguinte")

    def test_nao_volta_no_dia_seguinte_ate_sim(self):
        self.dia = SEGUNDA
        self._responder("nao")
        self.assertFalse(self._tem_pergunta(), "o Não cala a pergunta hoje")
        linha = self._linha()
        self.assertEqual((linha.resposta, linha.nao_vezes, linha.ultimo_nao), ("nao", 1, SEGUNDA))
        self.dia = TERCA
        self.assertTrue(self._tem_pergunta(), "volta na terça")
        self._responder("nao")
        self.assertFalse(self._tem_pergunta())
        self.dia = QUARTA
        self.assertTrue(self._tem_pergunta(), "volta na quarta")
        Semanal = self.env["gz.recepcao.relatorio.semanal"]
        fim = fields.Datetime.to_datetime("2030-01-09 18:00:00")
        self.assertEqual(Semanal._gz_dados(self.u1, fim - timedelta(days=7), fim)["coop_segunda"],
                         "não enviado (respondido Não 2 vezes)")
        self._responder("sim")
        self.dia = QUINTA
        self.assertFalse(self._tem_pergunta())
        self.assertEqual(self._linha().nao_vezes, 2)
        dados = Semanal._gz_dados(self.u1, fim - timedelta(days=7), fim)
        self.assertEqual((dados["coop_segunda"], dados["coop_segunda_de"]), ("enviado", "07/01"))
        # sem resposta, na outra semana; o e-mail ao gestor leva a linha
        fim2 = fim + timedelta(days=7)
        self.assertEqual(Semanal._gz_dados(self.u1, fim, fim2)["coop_segunda"], "sem resposta")
        corpo = self.env["ir.qweb"].sudo()._render(
            "gz_portal_recepcao.email_relatorio_semanal",
            {"d": Semanal._gz_dados(self.u1, fim - timedelta(days=7), fim)})
        self.assertIn("Relatório à cooperativa (semana de 07/01)", _texto(str(corpo)))
        # o registro da área
        atos = self.env["gz.recepcao.log"].sudo().search(
            [("empresa_id", "=", self.u1.id), ("ato", "=", "respondeu_envio")], order="id")
        self.assertEqual(atos.mapped("campo"), ["nao", "nao", "sim"])
        self.assertEqual(atos.usuario_id, self.recep1)

    def test_resumo_semanal_conta_os_sim_do_ja_enviou(self):
        """V4: a linha dos "Sim" do "Já enviou?" dos relatórios baixados continua ao lado da linha
        da pergunta de segunda (V15)."""
        Semanal = self.env["gz.recepcao.relatorio.semanal"]
        fim = fields.Datetime.now()
        inicio = fim - timedelta(days=7)
        self.assertEqual(Semanal._gz_dados(self.u1, inicio, fim)["coop_semana"],
                         "nenhum relatório marcado como enviado")
        Exportacao = self.env["gz.recepcao.exportacao"].sudo()
        for tipo, chave in (("inclusao", "p1"), ("inclusao", "p1"), ("exclusao", "p2")):
            Exportacao.create({
                "empresa_id": self.u1.id, "convenio_id": self.d1["coop"].id, "tipo": tipo,
                "formato": "pdf", "inicio": fim.date(), "fim": fim.date(), "chave": chave,
                "usuario_id": self.recep1.id, "resposta": "sim",
                "respondido_por_id": self.recep1.id, "respondido_em": fim - timedelta(hours=1)})
        # o PDF e o pacote da mesma página são UM "Sim"
        self.assertEqual(Semanal._gz_dados(self.u1, inicio, fim)["coop_semana"],
                         "inclusão: 1, exclusão: 1")
        corpo = self.env["ir.qweb"].sudo()._render(
            "gz_portal_recepcao.email_relatorio_semanal",
            {"d": Semanal._gz_dados(self.u1, inicio, fim)})
        self.assertIn("Relatórios à cooperativa marcados como enviados na semana", _texto(str(corpo)))

    def test_outra_unidade_nao_e_afetada(self):
        self.dia = SEGUNDA
        self._responder("sim")
        self.assertFalse(self._tem_pergunta())
        self._entrar(self.recep[self.u2.id])
        self.assertTrue(self._tem_pergunta(), "a resposta da unidade 1 não vale para a 2")
        self.assertFalse(self._linha(self.u2))
        # a recepcionista de duas unidades responde pela unidade da SESSÃO
        self._entrar(self.recep_12)
        self._escolher(self.u2)
        self._responder("nao_havia")
        self.assertEqual(self._linha(self.u2).resposta, "nao_havia")
        self.assertEqual(self._linha(self.u1).resposta, "sim")

    def test_sem_convenio_nao_pergunta(self):
        self.dia = SEGUNDA
        self.env["res.partner"].search([("is_convenio", "=", True),
                                        ("convenio_company_id", "=", self.u1.id)]).write(
            {"convenio_company_id": False})
        self.assertFalse(self._tem_pergunta())
        self.assertFalse(self.env["gz.recepcao.envio.semana"]._gz_responder(self.u1, "sim"))
        dados = self.env["gz.recepcao.relatorio.semanal"]._gz_dados(
            self.u1, fields.Datetime.now() - timedelta(days=7), fields.Datetime.now())
        self.assertIsNone(dados.get("coop_segunda"))
        self.assertIsNone(dados.get("coop_semana"))

    def test_so_pelo_servidor(self):
        self.dia = SEGUNDA
        Modelo = self.env["gz.recepcao.envio.semana"]
        # resposta forjada, sem pergunta hoje, sem CSRF: nada gravado
        self._responder("enviei")
        self.assertFalse(self._linha())
        resp = self.url_open(AREA + "/envio_semana", data={"resposta": "sim"},
                             allow_redirects=False)
        self.assertIn(resp.status_code, (400, 403))
        self.assertFalse(self._linha())
        # pelo RPC (sessão da recepcionista): recusado
        for metodo, args in (("create", [{"empresa_id": self.u1.id, "semana": "2030-W02",
                                          "resposta": "sim"}]),
                             ("search_read", [[]]),
                             ("_gz_responder", [self.u1.id, "sim"])):
            with self.subTest(metodo=metodo), self.assertRaises(JsonRpcException):
                self.make_jsonrpc_request("/web/dataset/call_kw", {
                    "model": "gz.recepcao.envio.semana", "method": metodo, "args": args,
                    "kwargs": {}})
        self.assertFalse(self._linha())
        # fora de `sudo`, nem o interno nem o admin gravam; não se apaga
        with self.assertRaises(AccessError):
            Modelo.with_user(self.interno).create({"empresa_id": self.u1.id, "semana": "x"})
        with self.assertRaises(AccessError):
            Modelo.with_user(self.env.ref("base.user_admin")).create(
                {"empresa_id": self.u1.id, "semana": "2030-W02", "resposta": "sim"})
        self._responder("sim")
        with self.assertRaises(AccessError):
            self._linha().with_user(self.env.ref("base.user_admin")).write({"resposta": "nao"})
        with self.assertRaises(Exception):
            self._linha().sudo().unlink()
        # porta: portal sem o grupo não chega
        self._entrar(self.portal_sem_grupo)
        self.assertEqual(self.url_open(AREA + "/envio_semana", data={"resposta": "sim"},
                                       allow_redirects=False).status_code in (400, 404), True)


@tagged("post_install", "-at_install", "gz_up_fr13", "gz_portal_recepcao")
class TestFR13Prazo(_FR13, HttpCase):
    """O achado de produção: `gz_adesao_prazo_horas = 999999999`."""

    def _pedido_na_conferencia_ha(self, dias):
        pedido = self.d1["conferir"].sudo()
        velho = fields.Datetime.now() - timedelta(days=dias)
        pedido.write({"enviada_em": velho, "prazo_em": velho + timedelta(hours=2),
                      "atrasada": True, "escalada_em": velho + timedelta(hours=3)})
        return pedido

    def _vencidos(self):
        Consulta = self.env["gz.recepcao.consulta"]
        return set(self.env["gz.clinica.adesao"].sudo().search(
            Consulta._gz_dominio_aba(self.u1, "conferir", "vencidos")).ids)

    def test_prazo_gigante_nao_vira_vencido(self):
        pedido = self._pedido_na_conferencia_ha(3)
        self.assertIn(pedido.id, self._vencidos())
        # o valor de produção (gravado antes da trava): direto no banco
        self.env.cr.execute("UPDATE res_company SET gz_adesao_prazo_horas = 999999999 WHERE id = %s",
                            (self.u1.id,))
        self.u1.invalidate_recordset()
        mensagens = self.env["mail.message"].sudo().search_count([])
        emails = self.env["mail.mail"].sudo().search_count([])
        self.assertEqual(self.u1._gz_adesao_prazo_horas_efetivo(), 720.0)
        self.assertGreater(pedido._gz_prazo(pedido.enviada_em), fields.Datetime.now())
        self.u1._gz_adesao_recalcular_prazos()
        pedido.invalidate_recordset()
        self.assertGreater(pedido.prazo_em, fields.Datetime.now())
        self.assertFalse(pedido.atrasada)
        self.assertNotIn(pedido.id, self._vencidos())
        self.assertNotIn("vencido", _texto(_bloco(self._pagina())))
        lista = _texto(self.url_open(AREA + "?aba=conferir").text)
        self.assertNotIn("— prazo vencido", lista)
        self.assertNotIn("999999999", lista)
        # sem aviso nem e-mail
        self.assertEqual(self.env["mail.message"].sudo().search_count([]), mensagens)
        self.assertEqual(self.env["mail.mail"].sudo().search_count([]), emails)
        # a frase do prazo em linguagem simples, com o limite
        self.assertEqual(pedido._gz_prazo_tamanho(), "em até 720 horas de expediente")

    def test_prazo_de_duas_horas_vence_e_a_mudanca_refaz_o_prazo(self):
        pedido = self._pedido_na_conferencia_ha(3)
        self.u1.write({"gz_adesao_prazo_horas": 24})
        pedido.invalidate_recordset()
        self.assertGreater(pedido.prazo_em, pedido.enviada_em + timedelta(hours=24))
        self.u1.write({"gz_adesao_prazo_horas": 2})
        pedido.invalidate_recordset()
        self.assertLessEqual(pedido.prazo_em, fields.Datetime.now())
        self.assertIn(pedido.id, self._vencidos())
        self.assertIn("1 contrato vencido", _texto(_bloco(self._pagina())))
        self.u1.write({"gz_adesao_prazo_horas": 4})
        novo = self.env["gz.clinica.adesao"].new({"company_id": self.u1.id})
        self.assertEqual(novo._gz_prazo_tamanho(), "em até 4 horas de expediente")

    def test_migracao_refaz_o_prazo_dos_abertos_com_o_valor_atual(self):
        """O -u (19.0.5.26.0) refaz uma vez o prazo dos pedidos ABERTOS com o prazo ATUAL da unidade
        (em produção, 24 h), sem aviso nem e-mail."""
        import importlib.util
        from odoo.modules.module import get_module_path
        caminho = get_module_path("gz_clinica_adesao") + \
            "/migrations/19.0.5.26.0/post-10-fr13-prazo.py"
        spec = importlib.util.spec_from_file_location("gz_fr13_mig", caminho)
        migracao = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migracao)
        pedido = self._pedido_na_conferencia_ha(1)
        pedido.write({"enviada_em": fields.Datetime.now() - timedelta(hours=1)})
        self.env.cr.execute("UPDATE res_company SET gz_adesao_prazo_horas = 24 WHERE id = %s",
                            (self.u1.id,))
        self.u1.invalidate_recordset()
        self.assertIn(pedido.id, self._vencidos(), "o carimbo antigo")
        mensagens = self.env["mail.message"].sudo().search_count([])
        emails = self.env["mail.mail"].sudo().search_count([])
        self.env.flush_all()
        migracao.migrate(self.env.cr, "19.0.5.25.0")
        self.env.invalidate_all()
        self.assertEqual(pedido.prazo_em, pedido._gz_prazo(pedido.enviada_em))
        self.assertGreater(pedido.prazo_em, fields.Datetime.now())
        self.assertFalse(pedido.atrasada)
        self.assertNotIn(pedido.id, self._vencidos())
        self.assertEqual(self.env["mail.message"].sudo().search_count([]), mensagens)
        self.assertEqual(self.env["mail.mail"].sudo().search_count([]), emails)

    def test_valor_fora_do_intervalo_recusado_ao_salvar(self):
        for valor in (999999999, 721, 0, -1, 0.5):
            with self.subTest(valor=valor), self.assertRaises(ValidationError) as erro:
                self.u1.write({"gz_adesao_prazo_horas": valor})
            self.assertIn("entre 1 e 720 horas", str(erro.exception))
        for valor in (1, 1.5, 24, 720):
            self.u1.write({"gz_adesao_prazo_horas": valor})
            self.assertEqual(self.u1._gz_adesao_prazo_horas_efetivo(), float(valor))
