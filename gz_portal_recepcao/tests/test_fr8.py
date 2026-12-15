# -*- coding: utf-8 -*-
"""FR8 (pedidos do dono, 24/10/2026): "Aprovar e abrir o próximo", "Meu dia", Esperando → Ligar
(atrasado pelo "Termo parado há (dias)" da unidade), a ficha do atrasado, a tela "Ligar" única com o
roteiro e os resultados (e a retenção do cancelamento) e a aba "Auditoria" (A enviar → Enviado; FR11:
sem a marca "Autorizado", roteiros globais — os testes daqui foram ajustados de propósito).

Vermelhos contra `entrega-2310b`: o botão, os cartões, as rotas (/auditoria, /declinou,
/cancelamento/ligar), os campos (`gz_rc_ligar_depois`, `gz_rc_dia_envio`, os roteiros) e o modelo
`gz.recepcao.cooperativa` não existem; o "Esperando" não manda o parado para "Ligar"."""
import re
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, ATO, CSRF, FORM_CANCELAMENTO_LIGAR, CenarioRecepcao, arvore, campos
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

#: os carimbos do "parado" (os de `_gz_parado_movimentacao` + o devolvido da área)
CARIMBOS_ESPERANDO = ("identificada_em", "primeiro_envio_em", "enviada_em", "alterada_em",
                      "reenvio_assinatura_em", "gz_rc_devolvido_em")


def _texto(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


class _FR8(CenarioRecepcao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()
        for empresa in cls.unidades:
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0,
                           "gz_adesao_parado_dias": 3})
            empresa._gz_adesao_mensagens_garantir()

    def setUp(self):
        super().setUp()
        for dados in self.dados.values():
            for chave in ("conferir", "conferir_cadastro", "documentos", "ligar"):
                dados[chave].sudo().primeiro_envio_em = dados[chave].enviada_em
            cadastro = dados["conferir_cadastro"].sudo()
            cadastro.titular_id.name = cadastro.t_nome
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        self._entrar(self.recep1)

    # ── utilidades ────────────────────────────────────────────────────
    def _atrasar(self, pedido, dias=5):
        """O pedido parado há `dias` dias (todos os carimbos e a criação para trás)."""
        velho = fields.Datetime.now() - timedelta(days=dias)
        partes = ", ".join("%s = CASE WHEN %s IS NULL THEN NULL ELSE %%(v)s END" % (c, c)
                           for c in CARIMBOS_ESPERANDO)
        self.env.cr.execute("UPDATE gz_clinica_adesao SET create_date = %%(v)s, %s WHERE id = "
                            "%%(i)s" % partes, {"v": velho, "i": pedido.id})
        pedido.invalidate_recordset()

    def _ids(self, aba, unidade=None):
        Consulta = self.env["gz.recepcao.consulta"]
        return set(self.env["gz.clinica.adesao"].sudo().search(
            Consulta._gz_dominio_aba(unidade or self.u1, aba)).ids)

    def _ato_ligacao(self, pedido, dados):
        # o código de ato de uma página da área com formulário (a ficha do pedido)
        return self._ato(AREA + "/pedido/%d/ligacao" % pedido.id, dados,
                         AREA + "/pedido/%d" % pedido.id)

    def _inclusao(self, coop, nome="Lucia Auditoria Costa", cpf="623456781", uc="7711002-2"):
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        titular = self.env["res.partner"].create({"name": nome, "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO,
                                                  "vat": _cpf(cpf)})
        vinculo = Vinculo.create({"paciente_id": titular.id, "convenio_id": coop.id,
                                  "numero_identificacao": uc,
                                  "data_adesao": fields.Date.today()})
        Vinculo._gz_incluir_dependentes(vinculo, [
            {"nome": "Teo %s" % nome, "data_nascimento": "2014-04-05", "sexo": "M",
             "cpf": _cpf(str(int(cpf) + 100))}], origem="autoatendimento", ativo=True)
        return titular

    def _aprovar(self, pedido):
        return self._ato(AREA + "/pedido/%d/aprovar" % pedido.id, self._checklist_ok(pedido),
                         AREA + "/pedido/%d" % pedido.id)


@tagged("post_install", "-at_install", "gz_up_fr8", "gz_portal_recepcao")
class TestFR8(_FR8, HttpCase):

    # ── 1. Aprovar e abrir o próximo ───────────────────────────────────
    def test_aprovar_e_abrir_o_proximo(self):
        inc, cad = self.d1["conferir"], self.d1["conferir_cadastro"]
        html = self.url_open(AREA + "/pedido/%d" % inc.id).text
        self.assertIn("Aprovar e abrir o próximo", html)
        # obra 0811 (L3; mockup 402/531, UIX §4.3): o voltar da ficha leva à fila "Para conferir"
        self.assertIn('class="gz-voltar" href="/recepcao/contratos?aba=conferir"', html)
        self.assertIn("Para conferir", html)
        self.assertNotIn(">Aprovar</button>", html)
        resposta = self._aprovar(inc)
        destino = resposta.headers.get("Location", "")
        self.assertIn("/pedido/%d" % cad.id, destino, self._erros(resposta.text))
        self.assertIn("aviso=aprovado", destino)
        self.assertIn("%s aprovado ✓" % inc.name, self.url_open(destino).text)
        # o ap= de outro pedido (não aprovado, ou de outra unidade) não vira aviso
        outro = self.dados[self.u2.id]["resolvido"]
        pagina = self.url_open(AREA + "?aviso=aprovado&ap=%d" % outro.id).text
        self.assertNotIn("%s aprovado" % outro.name, pagina)

    def test_sem_proximo_volta_a_lista_com_fila_zerada(self):
        self.d1["conferir_cadastro"].sudo().write({"estado": "cancelada"})
        inc = self.d1["conferir"]
        destino = self._aprovar(inc).headers.get("Location", "")
        self.assertTrue(destino.split("?")[0].endswith(AREA), destino)
        self.assertIn("zerada=1", destino)
        self.assertIn("Fila zerada", self.url_open(destino).text)

    # ── 2. Meu dia ─────────────────────────────────────────────────────
    def test_meu_dia_vencidos_e_ligar(self):
        self.d1["conferir"].sudo().write({"atrasada": True})
        html = self.url_open(AREA).text
        self.assertIn('data-gz-dia="vencidos"', html)
        self.assertIn("filtro=vencidos", html)
        self.assertIn('data-gz-dia="ligar"', html)
        self.assertNotIn('data-gz-dia="papel"', html, "o gancho do papel fica escondido")
        filtrada = self.url_open(AREA + "?aba=conferir&filtro=vencidos").text
        self.assertIn(self.d1["conferir"].name, filtrada)
        self.assertNotIn(self.d1["conferir_cadastro"].name, filtrada)
        # sem nada: FR13 — o texto diz que está tudo em dia (sem os links)
        self.d1["conferir"].sudo().write({"atrasada": False})
        self.d1["ligar"].sudo().write({"aviso_falhou": False})
        html = self.url_open(AREA).text
        self.assertIn("Tudo em dia por aqui.", html)
        self.assertNotIn('data-gz-dia="vencidos"', html)

    def test_conferencia_vencida_tambem_vai_ao_ligar(self):
        """V7 (dono, 10/11): o "Para conferir" com o prazo VENCIDO também aparece em "Ligar" (a
        recepção toma posição ativa) — sem sair do "Para conferir"; "Não atendeu" adia até amanhã."""
        pedido = self.d1["conferir"]
        self.assertNotIn(pedido.id, self._ids("ligar"))
        pedido.sudo().write({"atrasada": True})
        self.assertIn(pedido.id, self._ids("ligar"))
        self.assertIn(pedido.id, self._ids("conferir"))
        Consulta = self.env["gz.recepcao.consulta"]
        self.assertTrue(Consulta._gz_pode_ligar(self.u1, pedido))
        self.assertEqual(Consulta._gz_contexto_ligacao(self.u1, pedido), "conferencia")
        linha = Consulta._gz_linha_ligar(pedido, fields.Datetime.now(), None)
        self.assertIn("Conferência vencida", linha["motivo"])
        # "Não atendeu": sai do "Ligar" até amanhã, continua no "Para conferir"
        pedido.sudo().write({"gz_rc_ligar_depois": self.u1._gz_hoje() + timedelta(days=1)})
        self.assertNotIn(pedido.id, self._ids("ligar"))
        self.assertIn(pedido.id, self._ids("conferir"))

    def test_meu_dia_aguardando_papel_assinado(self):
        """r10: o cartão da FR9 (termo salvo para assinatura em papel) abre o filtro "Termo em papel";
        o atrasado em papel fica no "Esperando" (não tem telefone para ligar)."""
        self.assertNotIn('data-gz-dia="papel"', self.url_open(AREA).text)
        pedido = self.d1["crm"]
        self.env.cr.execute("UPDATE gz_clinica_adesao SET assinatura_papel = TRUE WHERE id = %s",
                            (pedido.id,))
        pedido.invalidate_recordset()
        self.assertTrue(pedido._gz_rc_aguarda_papel())
        html = self.url_open(AREA).text
        self.assertIn('data-gz-dia="papel"', html)
        self.assertIn("aguarda o termo assinado em papel", html)  # FR13: em texto
        self.assertIn("aba=esperando&amp;filtro=papel", html)
        self.assertIn(pedido.id, self._ids("esperando"))
        self._atrasar(pedido, 5)
        self.assertNotIn(pedido.id, self._ids("ligar"))
        self.assertIn(pedido.id, self._ids("esperando"))

    def test_meu_dia_dia_de_envio_a_cooperativa(self):
        coop = self.d1["coop"]
        hoje = self.u1._gz_hoje()
        self._inclusao(coop)
        coop.gz_rc_dia_envio = str(hoje.weekday())
        html = self.url_open(AREA).text
        # FR13: a frase do dia de envio (o nome do dia real), com o link para o Relatório de inclusão
        dias = dict(self.env["res.partner"]._fields["gz_rc_dia_envio"].selection)
        self.assertIn("Ah! E hoje é %s, dia de enviar o relatório das inclusões para a "
                      "cooperativa." % dias[str(hoje.weekday())].upper(), html)
        self.assertIn('<a href="/recepcao/contratos/relatorio"><b>Ah!', html)
        coop.gz_rc_dia_envio = str((hoje.weekday() + 1) % 7)
        self.assertNotIn("dia de enviar o relatório", self.url_open(AREA).text)
        self.assertEqual(self.env["res.partner"].create({"name": "Coop Nova"}).gz_rc_dia_envio,
                         "4", "padrão: sexta-feira")

    # ── 3. Esperando → Ligar ───────────────────────────────────────────
    def test_atrasado_sai_de_esperando_e_vai_para_ligar(self):
        # FR15 (dono, 26/10): o assinado sem fotos está SEMPRE no "Para conferir"; atrasado, também
        # entra no "Ligar" (que continuou igual)
        docs = self.d1["documentos"]
        self.assertIn(docs.id, self._ids("conferir"))
        self.assertNotIn(docs.id, self._ids("ligar"))
        self._atrasar(docs, 5)
        self.assertIn(docs.id, self._ids("conferir"))
        self.assertIn(docs.id, self._ids("ligar"))
        lista = _texto(self.url_open(AREA + "?aba=ligar").text)
        self.assertIn("Atrasado há 5 dias", lista)
        # o prazo é o da unidade ("Termo parado há (dias)"); 0 desliga
        self.u1.gz_adesao_parado_dias = 10
        self.assertNotIn(docs.id, self._ids("ligar"))
        self.u1.gz_adesao_parado_dias = 0
        self.assertNotIn(docs.id, self._ids("ligar"))

    def test_cinco_unidades_cada_uma_com_o_seu_prazo(self):
        for empresa in self.unidades:
            docs = self.dados[empresa.id]["documentos"]
            self._atrasar(docs, 4)
            self.assertIn(docs.id, self._ids("ligar", empresa), empresa.name)
            for outra in self.unidades - empresa:
                self.assertNotIn(docs.id, self._ids("ligar", outra))

    # ── 4. a ficha do atrasado ─────────────────────────────────────────
    def test_ficha_do_atrasado_com_o_bloco_no_topo(self):
        docs = self.d1["documentos"]
        html = self.url_open(AREA + "/pedido/%d" % docs.id).text
        self.assertNotIn("Ligar para o titular", html)
        self.assertNotIn("já está atrasado", html)
        self._atrasar(docs, 5)
        html = self.url_open(AREA + "/pedido/%d" % docs.id).text
        coluna = html.split('class="gz-dados-col"')[1]
        self.assertLess(coluna.find("data-gz-atrasado"), coluna.find('class="gz-dados"'),
                        "o bloco vem antes dos dados")
        self.assertGreaterEqual(coluna.find("data-gz-atrasado"), 0)
        self.assertIn("Este pedido já está atrasado. Entre em contato por telefone com o "
                      "associado.", html)
        for esperado in ("Ligar para o titular", "Capturar no balcão", "Reenviar o link",
                         "Algo não confere"):
            self.assertIn(esperado, html)

    # ── 5. a tela Ligar e os resultados ────────────────────────────────
    def _tela(self, pedido):
        return self._post(AREA + "/pedido/%d/telefone" % pedido.id, {}, pagina=AREA + "?aba=ligar")

    def test_tela_ligar_com_roteiro_e_atalhos(self):
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        html = self._tela(docs).text
        texto = _texto(html)
        self.assertIn("tel:+55", html)
        self.assertIn(docs.name, html)
        self.assertIn("Roteiro sugerido", texto)
        self.assertIn("Aqui é da recepção da Convsul ALF", texto)
        for botao in ("Atendeu e fechamos o contrato", "Atendeu e declinou do contrato",
                      "Não atendeu, nova tentativa amanhã", "Número errado", "Caixa postal",
                      "Reenviar link do contrato", "Editar contrato"):
            self.assertIn(botao, texto)
        self.assertIn("gz-btn-verde", html)
        self.assertIn("gz-btn-vermelho", html)
        self.assertIn("gz-btn-laranja", html)
        # o roteiro (FR11: GLOBAL, nas Definições), com as variáveis
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal_recepcao.roteiro_atrasado",
            "<p>Oi {nome}, pedido {pedido} da {unidade} ({convenio}).</p>")
        texto = _texto(self._tela(docs).text)
        self.assertIn("pedido %s da Convsul ALF" % docs.name, texto)
        with self.assertRaises(Exception):
            self.env["res.config.settings"].create({"gz_rc_roteiro_atrasado": "Oi {cpf}"})

    def test_nao_atendeu_volta_amanha_e_continua_no_esperando(self):
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        for resultado in ("nao_atendeu",):
            resposta = self._ato_ligacao(docs, {"resultado": resultado})
            self.assertIn("aviso=ligacao_amanha", resposta.headers.get("Location", ""))
        docs.invalidate_recordset()
        self.assertEqual(docs.gz_rc_ligar_depois, self.u1._gz_hoje() + timedelta(days=1))
        self.assertNotIn(docs.id, self._ids("ligar"))
        self.assertIn(docs.id, self._ids("conferir"), "nunca some de todas as abas")
        # amanhã volta sozinho
        docs.sudo().write({"gz_rc_ligar_depois": self.u1._gz_hoje()})
        self.assertIn(docs.id, self._ids("ligar"))
        nota = docs.message_ids.filtered(lambda m: "Nova tentativa amanhã" in (m.body or ""))
        self.assertEqual(nota.author_id, self.recep1.partner_id)
        registro = self.env["gz.recepcao.log"].search([("pedido_id", "=", docs.id),
                                                       ("ato", "=", "ligou")])
        self.assertEqual(registro.campo, "atrasado:nao_atendeu")

    def test_caixa_postal_e_numero_errado_contam_como_nao_atendeu(self):
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        self._ato_ligacao(docs, {"resultado": "caixa_postal"})
        docs.invalidate_recordset()
        self.assertTrue(docs.gz_rc_ligar_depois)
        dados = self.env["gz.recepcao.relatorio.semanal"]._gz_dados(
            self.u1, fields.Datetime.now() - timedelta(days=1), fields.Datetime.now())
        self.assertIn({"rotulo": "Não atendeu", "n": 1}, dados["ligacoes"])

    def test_fechou_pergunta_se_reenvia_o_link(self):
        pedido = self.d1["ligar"]
        pergunta = self._ato_ligacao(pedido, {"resultado": "fechou"})
        self.assertIn("Reenviar o link agora?", pergunta.text)
        self.assertFalse(self.env["gz.recepcao.log"].search_count(
            [("pedido_id", "=", pedido.id), ("ato", "=", "ligou")]), "nada registrado ainda")
        csrf = CSRF.search(pergunta.text).group(1)
        ato = ATO.search(pergunta.text).group(1)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/ligacao" % pedido.id, data={
                "csrf_token": csrf, "ato": ato, "resultado": "fechou", "reenviar": "sim"},
                allow_redirects=False)
        pedido.invalidate_recordset()
        self.assertFalse(pedido.aviso_falhou)
        self.assertEqual(pedido.gz_rc_ligar_depois, self.u1._gz_hoje() + timedelta(days=1))
        self.assertTrue(pedido.message_ids.filtered(
            lambda m: "atendeu e fechamos o contrato" in (m.body or "")))
        destino = resposta.headers.get("Location", "") or resposta.text
        self.assertTrue("ligacao_fechou" in destino or "NÃO foi reenviado" in destino, destino)

    def test_declinou_encerra_com_o_motivo(self):
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        pagina = self.url_open(AREA + "/pedido/%d/declinou" % docs.id).text
        for motivo in ("Achou caro", "Não vai usar agora", "Outro motivo"):
            self.assertIn(motivo, pagina)
        csrf = CSRF.search(pagina).group(1)
        ato = ATO.search(pagina).group(1)
        # o motivo forjado (fora da lista) não encerra
        with mute_logger(*SILENCIO):
            ruim = self.url_open(AREA + "/pedido/%d/ligacao" % docs.id, data={
                "csrf_token": csrf, "ato": ato, "resultado": "declinou", "motivo": "99"})
        self.assertIn("Escolha o motivo", ruim.text)
        pagina = self.url_open(AREA + "/pedido/%d/declinou" % docs.id).text
        ato = ATO.search(pagina).group(1)
        # auditoria funcional da r8: o 1º motivo (posição 0) tem valor no rádio e pode ser escolhido
        radios = arvore(pagina).xpath('//input[@type="radio"][@name="motivo"]')
        self.assertEqual(len(radios), 6)
        self.assertTrue(all(r.get("value") is not None for r in radios),
                        [dict(r.attrib) for r in radios])
        primeiro = radios[0].get("value")
        self.assertEqual(primeiro, "0")
        with mute_logger(*SILENCIO):
            self.url_open(AREA + "/pedido/%d/ligacao" % docs.id, data={
                "csrf_token": csrf, "ato": ato, "resultado": "declinou", "motivo": primeiro,
                "texto": "Vai pensar."}, allow_redirects=False)
        docs.invalidate_recordset()
        self.assertEqual(docs.estado, "cancelada")
        self.assertIn("Declinou do contrato na ligação: Achou caro", docs.motivo_pendencia)
        self.assertIn("Vai pensar.", docs.motivo_pendencia)
        self.assertFalse(docs.envio_ids.filtered(lambda e: e.momento == "cancelado"),
                         "sem mensagem ao associado")
        dados = self.env["gz.recepcao.relatorio.semanal"]._gz_dados(
            self.u1, fields.Datetime.now() - timedelta(days=1), fields.Datetime.now())
        self.assertIn({"rotulo": "Achou caro", "n": 1}, dados["declinios"])

    def test_ligacao_de_pedido_de_outra_unidade_e_fora_da_lista(self):
        de_outra = self.dados[self.u2.id]["documentos"]
        docs_minha = self.d1["documentos"]
        self._atrasar(de_outra, 5)
        resposta = self._ato(AREA + "/pedido/%d/ligacao" % de_outra.id,
                             {"resultado": "nao_atendeu"}, AREA + "/pedido/%d" % docs_minha.id)
        self.assertEqual(resposta.status_code, 404)
        de_outra.invalidate_recordset()
        self.assertFalse(de_outra.gz_rc_ligar_depois)
        # o pedido da unidade que não está para ligar: recusado
        conf = self.d1["conferir"]
        resposta = self._ato_ligacao(conf, {"resultado": "nao_atendeu"})
        self.assertIn("já saiu da lista de ligações", resposta.text)

    def test_campo_do_servidor_nao_se_grava_por_rpc(self):
        with self.assertRaises(AccessError):
            self.d1["documentos"].with_user(self.interno).write(
                {"gz_rc_ligar_depois": fields.Date.today()})

    # ── 5. retenção do cancelamento (conselho: registra ANTES de ligar) ───
    def _retencao(self, resultado=None):
        titular = self.d1["titular"]
        html = self.url_open(AREA + "/cancelamento").text
        with mute_logger(*SILENCIO):
            revisao = self.url_open(AREA + "/cancelamento", data={
                "csrf_token": CSRF.search(html).group(1), "cpf": titular.vat,
                "canal": "telefone", "atendeu": "Rosana", "data": "", "hora": "",
                "etapa": "revisar"})
        dados = campos(revisao.text, FORM_CANCELAMENTO_LIGAR)
        with mute_logger(*SILENCIO):
            aberta = self.url_open(AREA + "/cancelamento/ligar", data=dados,
                                   allow_redirects=False)
        self.assertEqual(aberta.status_code, 303, aberta.text[-500:])
        tela = self.url_open(aberta.headers["Location"])
        if not resultado:
            return tela
        acao = arvore(tela.text).xpath('//form[starts-with(@action, "/recepcao/contratos/'
                                       'cancelamento/")][contains(@action, "/ligacao")]/@action')
        self.assertTrue(acao, "a tela Ligar da retenção sem o formulário do resultado")
        ato = ATO.search(tela.text).group(1)
        with mute_logger(*SILENCIO):
            return self.url_open(acao[0], data={
                "csrf_token": CSRF.search(tela.text).group(1), "ato": ato,
                "resultado": resultado}, allow_redirects=False)

    def _desistencias(self):
        return self.env["gz.recepcao.desistencia"].sudo().search(
            [("empresa_id", "=", self.u1.id)])

    def test_retencao_registra_antes_e_mostra_a_tela(self):
        tela = self._retencao()
        self.assertEqual(len(self._desistencias()), 1, "o pedido é registrado ao abrir a tela")
        texto = _texto(tela.text)
        for esperado in ("Roteiro de retenção", "Recebemos o seu pedido para cancelar",
                         "Manteve o contrato", "Mantém o cancelamento",
                         "Não atendeu, nova tentativa amanhã", "já registrado"):
            self.assertIn(esperado, texto)
        self.assertIn("tel:+55", tela.text)
        self.assertNotIn("Atendeu e fechamos", texto)

    def test_retencao_manteve_grava_a_reversao_no_registro(self):
        resposta = self._retencao("manteve")
        self.assertIn("aviso=retencao_manteve", resposta.headers.get("Location", ""))
        registro = self._desistencias()
        self.assertEqual(len(registro), 1)
        self.assertEqual(registro.retencao_resultado, "manteve")
        self.assertEqual(registro.revertido_por_id, self.recep1)
        self.assertFalse(registro.activity_ids, "as tarefas do gestor se encerram com o aviso")
        self.assertTrue(self.d1["vinculo"].ativo)
        # a reversão não se grava de fora (nem a data do pedido muda)
        with self.assertRaises(Exception):
            registro.sudo().write({"retencao_resultado": False})
        with self.assertRaises(Exception):
            registro.sudo().write({"data_pedido": fields.Datetime.now()})

    def test_retencao_nao_atendeu_nao_perde_o_pedido(self):
        self._retencao("nao_atendeu")
        registro = self._desistencias()
        self.assertEqual(len(registro), 1)
        self.assertFalse(registro.retencao_resultado)
        self.assertTrue(registro.activity_ids)

    def test_retencao_mantem_o_cancelamento(self):
        resposta = self._retencao("mantem_cancelamento")
        self.assertIn("Pedido registrado", resposta.text)
        self.assertEqual(len(self._desistencias()), 1)
        self.assertTrue(self.d1["vinculo"].ativo, "nada é cancelado")

    def test_retencao_de_outra_unidade_e_neutra(self):
        self._retencao()
        registro = self._desistencias()
        self._entrar(self.recep[self.u2.id])
        self.assertEqual(self._get(AREA + "/cancelamento/%d/ligar" % registro.id).status_code, 404)

    def test_confirmacao_do_cancelamento_tem_o_ligar(self):
        html = self.url_open(AREA + "/cancelamento").text
        with mute_logger(*SILENCIO):
            revisao = self.url_open(AREA + "/cancelamento", data={
                "csrf_token": CSRF.search(html).group(1), "cpf": self.d1["titular"].vat,
                "canal": "telefone", "atendeu": "", "data": "", "hora": "", "etapa": "revisar"})
        self.assertIn("/recepcao/contratos/cancelamento/ligar", revisao.text)
        self.assertIn("Registrar e ligar para o titular", revisao.text)

    def test_auditoria_inicio_gravado_na_instalacao(self):
        principal = self.env.ref("base.main_company")
        self.assertTrue(principal.gz_rc_coop_desde, "gravado no -u (só se vazio)")
        principal.gz_rc_coop_desde = "2026-01-02"
        self.env["res.company"]._gz_rc_coop_gravar_desde()
        self.assertEqual(str(principal.gz_rc_coop_desde), "2026-01-02", "não sobrescreve")

    # ── 6. Auditoria ───────────────────────────────────────────────────
    def test_auditoria_ciclo_enviado(self):
        """Obra 0811 · REL (item 2, "baixar ≠ enviar"; O5): baixar o relatório NÃO marca "Enviado"
        (antes, FR8/FR11: o download marcava); a marca vem do "Sim, enviei", e a Auditoria mostra
        quem fez o quê (o envio confirmado), não a lista dos contratos."""
        coop = self.d1["coop"]
        self._inclusao(coop)
        html = self.url_open(AREA + "/auditoria").text
        self.assertIn(">Auditoria", html)
        self.assertNotIn(">Cooperativa", html)
        self.assertNotIn("lista de retorno", html, "a importação saiu do escopo (dica sem ela)")
        self.assertTrue(self.env["gz.recepcao.log"].search_count(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "viu_auditoria")]))
        self.assertEqual(self.env["gz.recepcao.consulta"]._gz_coop_resumo(self.u1)["a_enviar"], 1)
        # baixar o relatório NÃO marca "Enviado"
        rel = self.url_open(AREA + "/relatorio").text
        self.url_open(AREA + "/relatorio/pdf", data={"csrf_token": self._csrf(rel),
                                                     "periodo": "7"})
        self.assertEqual(self.env["gz.recepcao.consulta"]._gz_coop_resumo(self.u1)["a_enviar"], 1)
        # o "Sim, enviei" marca
        exportacao = self.env["gz.recepcao.exportacao"].sudo().search(
            [("usuario_id", "=", self.recep1.id)], limit=1)
        rel = self.url_open(AREA + "/relatorio").text
        self.assertIn("Já enviou?", rel)
        self.url_open(AREA + "/relatorio/enviou", data={
            "csrf_token": self._csrf(rel), "exportacao": str(exportacao.id), "resposta": "sim"},
            allow_redirects=False)
        self.assertEqual(self.env["gz.recepcao.consulta"]._gz_coop_resumo(self.u1)["a_enviar"], 0)
        html = self.url_open(AREA + "/auditoria").text
        self.assertIn("Enviou ao convênio", html)
        self.assertNotIn("Autorizado", html)

    def test_auditoria_so_o_servidor_grava_e_o_portal_nao_le(self):
        self._inclusao(self.d1["coop"])
        evento = self.env["gz.clinica.vinculo.evento"].search(
            [("convenio_id", "=", self.d1["coop"].id), ("tipo", "=", "inclusao")], limit=1)
        Ciclo = self.env["gz.recepcao.cooperativa"]
        with self.assertRaises(AccessError):
            Ciclo.with_user(self.interno).create({"evento_id": evento.id,
                                                  "empresa_id": self.u1.id})
        ciclo = Ciclo._gz_garantir(self.u1, evento)
        with self.assertRaises(AccessError):
            ciclo.with_user(self.recep1).read(["autorizado_em"])
        with self.assertRaises(AccessError):
            ciclo.with_user(self.interno).write({"autorizado_em": fields.Date.today()})
        # o ponto único da marca: exportação de outra unidade não marca o evento daqui
        marcados = self.env["gz.recepcao.relatorio"]._gz_marcar_enviado(self.u2, evento)
        self.assertEqual(marcados, 0)
        self.assertEqual(self.env["gz.recepcao.relatorio"]._gz_marcar_enviado(self.u1, evento), 1)
        self.assertEqual(self.env["gz.recepcao.relatorio"]._gz_marcar_enviado(self.u1, evento), 0)

    def test_auditoria_e_rotas_novas_com_a_porta(self):
        self._entrar(self.portal_sem_grupo)
        for caminho in ("/auditoria", "/pedido/%d/declinou" % self.d1["documentos"].id):
            self.assertEqual(self._get(AREA + caminho).status_code, 404, caminho)
