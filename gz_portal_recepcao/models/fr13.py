# -*- coding: utf-8 -*-
"""FR13 (pedido do dono, 24/10/2026 16:27):

1. **"Meu dia" em texto amigável** (`_gz_meu_dia_texto`): no lugar dos cartões, um bloco de
   boas-vindas no topo da área — "Olá, seja bem-vindo(a)! Alguns contratos precisam de sua atenção:
   temos 17 contratos vencidos, 1 precisa da sua ligação e 2 aguardam o termo assinado em papel."
   Cada número é um link para a aba/filtro (os mesmos dos cartões da FR8); a parte com zero some;
   singular e plural certos; nada pendente → "Tudo em dia por aqui.". No dia de envio do convênio
   (`gz_rc_dia_envio`, padrão sexta), a frase do relatório das inclusões, em destaque, com link
   para o Relatório de inclusão.
2. **A pergunta de segunda-feira** (`gz.recepcao.envio.semana`): às segundas, ao abrir a área, a
   unidade com convênio responde "Você enviou o relatório de novos associados à cooperativa na
   última sexta-feira?". "Sim" e "Não havia novos associados" encerram a semana (volta na próxima
   segunda); "Não" registra o "não" do dia e a pergunta volta no dia seguinte da MESMA semana
   (terça, quarta…) até alguém responder "Sim" ou "Não havia". O estado é POR UNIDADE e por semana
   ISO (a resposta de uma recepcionista vale para a unidade), nasce e muda só pelo servidor (a
   área, em `sudo`, pela porta única, com POST e CSRF); o relatório semanal ao gestor mostra o
   resultado da semana. V4 (09/11) tirou a pergunta ("UMA pergunta só: Já enviou?"); V15 (dono,
   10/11 13:03: "aquele popup questionando toda segunda… se tem, mantenha") a trouxe de volta,
   AO LADO do "Já enviou?" dos relatórios baixados e dos lembretes (o "Sim" de um relatório de
   inclusão baixado responde a semana certa, `_gz_responder_exportou`).
"""
from datetime import timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .fr8 import DIAS_SEMANA
from .relatorio import TIPOS_RELATORIO

RESPOSTAS_ENVIO = [("sim", "Enviado"), ("nao_havia", "Não havia novos associados"),
                   ("nao", "Não enviado")]
#: as respostas que encerram a semana (a pergunta só volta na próxima segunda)
RESPOSTAS_FINAIS = ("sim", "nao_havia")
DIA_PERGUNTA = 0  # segunda-feira
URL_RELATORIO = "/recepcao/contratos/relatorio"


def _plural(n, um, varios):
    return um if n == 1 else varios


def semana_iso(dia):
    ano, semana, _dia = dia.isocalendar()
    return "%04d-W%02d" % (ano, semana)


def nome_do_dia(codigo):
    return dict(DIAS_SEMANA).get(str(codigo), "Sexta-feira")


def ultimo_dia(codigo):
    """"na última sexta-feira", "no último sábado"."""
    nome = nome_do_dia(codigo).lower()
    return ("no último %s" if codigo in ("5", "6") else "na última %s") % nome


class GzRecepcaoEnvioSemana(models.Model):
    """A resposta da unidade à pergunta de segunda-feira, uma linha por (unidade, semana ISO)."""
    _name = "gz.recepcao.envio.semana"
    _description = "Gestão de Contratos: relatório à cooperativa enviado na semana"
    _order = "semana desc, id desc"
    _rec_name = "semana"

    empresa_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True,
                                 index=True, ondelete="cascade")
    semana = fields.Char("Semana (ISO)", required=True, readonly=True, index=True,
                         help="A semana em que a pergunta foi feita (a segunda-feira seguinte "
                              "ao dia de envio), no formato AAAA-Wnn.")
    resposta = fields.Selection(RESPOSTAS_ENVIO, "Resposta", readonly=True)
    respondido_por_id = fields.Many2one("res.users", "Respondido por", readonly=True,
                                        ondelete="restrict")
    respondido_em = fields.Datetime("Respondido em", readonly=True)
    nao_vezes = fields.Integer("Respondido \"Não\" (vezes)", readonly=True, default=0)
    ultimo_nao = fields.Date("Último \"Não\" (data da unidade)", readonly=True)

    _unidade_semana = models.Constraint("UNIQUE(empresa_id, semana)",
                                        "Cada unidade tem uma resposta por semana.")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(self.env._("A resposta sobre o relatório à cooperativa é gravada "
                                         "só pela Gestão de Contratos."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(self.env._("A resposta sobre o relatório à cooperativa é gravada "
                                         "só pela Gestão de Contratos."))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._("A resposta sobre o relatório à cooperativa não se apaga."))

    # ── a regra ───────────────────────────────────────────────────────
    @api.model
    def _gz_da_semana(self, unidade, dia):
        return self.sudo().search([("empresa_id", "=", unidade.id),
                                   ("semana", "=", semana_iso(dia))], limit=1)

    @api.model
    def _gz_dia_envio(self, unidade):
        """O dia de envio dos convênios da unidade (o do primeiro; padrão sexta), ou None sem
        convênio."""
        convenios = self.env["gz.recepcao.consulta"]._gz_convenios(unidade)
        if not convenios:
            return None
        return convenios[0].gz_rc_dia_envio or "4"

    @api.model
    def _gz_pergunta(self, unidade):
        """O texto da pergunta de hoje, ou None. Na segunda-feira (data da UNIDADE), se a semana
        não foi encerrada; nos outros dias da semana, só depois de um "Não" de um dia anterior
        (o "Não" de hoje cala a pergunta até amanhã). Sem convênio, nunca."""
        dia_envio = self._gz_dia_envio(unidade)
        if dia_envio is None:
            return None
        hoje = unidade._gz_hoje()
        linha = self._gz_da_semana(unidade, hoje)
        if linha.resposta in RESPOSTAS_FINAIS:
            return None
        if linha.ultimo_nao and linha.ultimo_nao >= hoje:
            return None
        if hoje.weekday() != DIA_PERGUNTA and linha.resposta != "nao":
            return None
        return "Você enviou o relatório de novos associados à cooperativa %s?" % ultimo_dia(
            dia_envio)

    @api.model
    def _gz_responder(self, unidade, resposta):
        """Grava a resposta da unidade (em `sudo`; quem chama passou pela porta). True se gravou;
        False se a resposta não vale ou não há pergunta hoje."""
        if resposta not in dict(RESPOSTAS_ENVIO) or not self._gz_pergunta(unidade):
            return False
        hoje = unidade._gz_hoje()
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (8613, unidade.id))
        linha = self._gz_da_semana(unidade, hoje)
        valores = {"resposta": resposta, "respondido_por_id": self.env.uid,
                   "respondido_em": fields.Datetime.now()}
        if resposta == "nao":
            valores.update(nao_vezes=(linha.nao_vezes or 0) + 1, ultimo_nao=hoje)
        if linha:
            linha.sudo().write(valores)
        else:
            self.sudo().create(dict(valores, empresa_id=unidade.id, semana=semana_iso(hoje)))
        return True

    @api.model
    def _gz_semana_do_exportou(self, unidade):
        """2610n (dono, 02/11): o "Sim" logo depois de exportar o relatório de inclusão responde a
        pergunta de QUAL semana. A desta semana, se ela ainda está em aberto (segunda sem resposta,
        ou um "Não" de um dia anterior); senão, a da próxima segunda — a pergunta de lá é sobre o
        envio que acabou de ser feito, e com o "Sim" ela não aparece. None: sem convênio, ou a
        semana certa já está encerrada (não pergunta de novo)."""
        if self._gz_dia_envio(unidade) is None:
            return None
        hoje = unidade._gz_hoje()
        atual = self._gz_da_semana(unidade, hoje)
        if atual.resposta not in RESPOSTAS_FINAIS and (
                hoje.weekday() == DIA_PERGUNTA or atual.resposta == "nao"):
            return semana_iso(hoje)
        proxima = hoje + timedelta(days=7 - hoje.weekday())
        if self._gz_da_semana(unidade, proxima).resposta in RESPOSTAS_FINAIS:
            return None
        return semana_iso(proxima)

    @api.model
    def _gz_responder_exportou(self, unidade):
        """Grava o "Sim" do relatório baixado na semana certa (em `sudo`; quem chama passou pela
        porta). True se gravou."""
        semana = self._gz_semana_do_exportou(unidade)
        if not semana:
            return False
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (8613, unidade.id))
        linha = self.sudo().search([("empresa_id", "=", unidade.id), ("semana", "=", semana)],
                                   limit=1)
        valores = {"resposta": "sim", "respondido_por_id": self.env.uid,
                   "respondido_em": fields.Datetime.now()}
        if linha:
            linha.sudo().write(valores)
        else:
            self.sudo().create(dict(valores, empresa_id=unidade.id, semana=semana))
        return True

    @api.model
    def _gz_situacao(self, unidade, dia):
        """A linha do relatório semanal ao gestor (a semana de `dia`), ou None sem convênio."""
        if self._gz_dia_envio(unidade) is None:
            return None
        linha = self._gz_da_semana(unidade, dia)
        if linha.resposta == "sim":
            return "enviado"
        if linha.resposta == "nao_havia":
            return "não havia novos"
        if linha.resposta == "nao":
            return "não enviado (respondido Não %d %s)" % (
                linha.nao_vezes, _plural(linha.nao_vezes, "vez", "vezes"))
        return "sem resposta"


class GzRecepcaoConsultaFR13(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_meu_dia_texto(self, unidade, contadores=None, coop=None):
        """O "Meu dia" em texto: {"partes": [{"texto", "url", "chave"}], "abertura", "envio"}.

        As contagens são as MESMAS dos cartões da FR8 (`_gz_meu_dia`): vencidos de "Para
        conferir", "Ligar" e "aguardando papel assinado". A frase do envio vem no dia de envio do
        convênio da unidade (o nome do dia real)."""
        cartoes = {c["chave"]: c for c in self._gz_meu_dia(unidade, contadores, coop)}
        partes = []
        for chave in ("vencidos", "ligar", "papel"):
            cartao = cartoes.get(chave)
            if not cartao or not cartao["numero"]:
                continue
            n = int(cartao["numero"])
            primeira = not partes
            if chave == "vencidos":
                texto = "%d %s" % (n, _plural(n, "contrato vencido", "contratos vencidos"))
            elif chave == "ligar":
                verbo = _plural(n, "precisa", "precisam")
                texto = ("%d %s que %s da sua ligação" % (n, _plural(n, "contrato", "contratos"),
                                                         verbo)) if primeira \
                    else "%d %s da sua ligação" % (n, verbo)
            else:
                verbo = _plural(n, "aguarda", "aguardam")
                texto = ("%d %s que %s o termo assinado em papel" % (
                    n, _plural(n, "contrato", "contratos"), verbo)) if primeira \
                    else "%d %s o termo assinado em papel" % (n, verbo)
            partes.append({"chave": chave, "texto": texto, "url": cartao["url"], "n": n})
        total = sum(p["n"] for p in partes)
        if not partes:
            abertura = "Tudo em dia por aqui."
        elif total == 1:
            abertura = "Um contrato precisa de sua atenção: temos"
        else:
            abertura = "Alguns contratos precisam de sua atenção: temos"
        for posicao, parte in enumerate(partes):
            if posicao == len(partes) - 1:
                parte["depois"] = "."
            elif posicao == len(partes) - 2:
                parte["depois"] = " e"
            else:
                parte["depois"] = ","
        hoje = unidade._gz_hoje()
        envio = ""
        for convenio in self._gz_convenios(unidade):
            if (convenio.gz_rc_dia_envio or "4") == str(hoje.weekday()):
                envio = "Ah! E hoje é %s, dia de enviar o relatório das inclusões para a " \
                        "cooperativa." % nome_do_dia(hoje.weekday()).upper()
                break
        # obra 0811 (ENG-REL-6): sem o `except Exception` que escondia qualquer erro daqui (a conta
        # só lê campos do pedido; um erro de verdade tem de aparecer, não virar "0 parados")
        limite = fields.Datetime.now() - timedelta(hours=48)
        # FR15: a lista do Esperando cresceu (tudo o que não foi assinado): um teto
        pedidos = self.env["gz.clinica.adesao"].search(
            self.env["gz.recepcao.consulta"]._gz_dominio_aba(unidade, "esperando"), limit=500)
        parados = sum(1 for pedido in pedidos
                      if (pedido._gz_parado_movimentacao() or limite) < limite)
        aviso48 = ("%d %s do associado %s parado%s há mais de 48 horas — vale uma ligação "
                   "para ajudar na conclusão." % (
                       parados, _plural(parados, "contrato que depende", "contratos que dependem"),
                       _plural(parados, "está", "estão"), "" if parados == 1 else "s")
                   ) if parados else ""
        # FR15: o assinado que ainda deve foto está no "Para conferir": a recepção resolve
        fotos = self.env["gz.clinica.adesao"].search_count(
            self.env["gz.recepcao.consulta"]._gz_dominio_aba(unidade, "conferir", "fotos"))
        aviso_fotos = ("%d %s, mas sem todas as fotos — abra, peça a foto (\"Algo não "
                       "confere…\" › \"Pedir nova foto\") ou suba na ficha, e aprove." % (
                           fotos, _plural(fotos, "contrato já assinado", "contratos já assinados"))
                       ) if fotos else ""
        return {"partes": partes, "abertura": abertura, "envio": envio,
                "aviso_fotos": aviso_fotos,
                "aviso_fotos_url": "/recepcao/contratos?aba=conferir&filtro=fotos",
                "aviso48": aviso48, "aviso48_url": "/recepcao/contratos?aba=esperando",
                "envio_url": URL_RELATORIO,
                "pergunta": self.env["gz.recepcao.envio.semana"]._gz_pergunta(unidade)}


class GzRecepcaoRelatorioSemanalFR13(models.AbstractModel):
    _inherit = "gz.recepcao.relatorio.semanal"

    @api.model
    def _gz_dados(self, unidade, inicio, fim):
        """V4: a linha "Relatórios à cooperativa marcados como enviados na semana" — o "Sim" do
        "Já enviou?" (`gz.recepcao.exportacao`). V15 (dono, 10/11 13:03): de novo também a linha da
        pergunta de segunda-feira (`coop_segunda`, a semana de `fim`)."""
        dados = super()._gz_dados(unidade, inicio, fim)
        if not self.env["gz.recepcao.consulta"]._gz_convenios(unidade):
            return dados
        dia = pytz.utc.localize(fim).astimezone(unidade._gz_fuso()).date()
        dados["coop_segunda"] = self.env["gz.recepcao.envio.semana"]._gz_situacao(unidade, dia)
        dados["coop_segunda_de"] = (dia - timedelta(days=dia.weekday())).strftime("%d/%m")
        respostas = self.env["gz.recepcao.exportacao"].sudo().search(
            [("empresa_id", "=", unidade.id), ("resposta", "=", "sim"),
             ("respondido_em", ">=", inicio), ("respondido_em", "<=", fim)])
        # um "Sim" = os arquivos da mesma página (`chave`)
        por_tipo = {}
        for chave in {(e.tipo, e.chave or "n%d" % e.id) for e in respostas}:
            por_tipo[chave[0]] = por_tipo.get(chave[0], 0) + 1
        rotulos = dict(TIPOS_RELATORIO)
        dados["coop_semana"] = ", ".join(
            "%s: %d" % (rotulos[tipo].lower(), por_tipo[tipo])
            for tipo, _rotulo in TIPOS_RELATORIO if por_tipo.get(tipo)) \
            or "nenhum relatório marcado como enviado"
        return dados
