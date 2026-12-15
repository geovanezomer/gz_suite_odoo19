# -*- coding: utf-8 -*-
"""Obra 0811 (L2) — os DADOS do "Meu dia" e das filas no visual novo (o mockup aprovado).

* `_gz_dia_cabecalho(unidade, usuario)`: a data e a saudação na hora LOCAL da unidade (Q4).
* `_gz_dia(unidade, contadores)`: os 4 números do topo (KPIs, cada um com o link da fila) e a
  "Semana na unidade" (contratos aprovados por dia, 7 dias; a altura da barra vem pronta: o
  template a põe em atributo do SVG, nunca em `style`).
* `_gz_o_que_fazer(unidade)`: os itens das filas no "O que fazer agora" (o formato do gancho em
  `ganchos_visual.py`). As faixas de `ordem` (outros lotes somam com `super()`):
    100 vencido · 150 "+N vencidos" · 200 vence hoje · 300 falta foto · 400 ligar (form) ·
    500 papel · 600 esperando parado há mais de 48 h · 700 lembrete da cooperativa (R4c, form
    "Já avisei") · 750 o mesmo da exclusão/cancelamento (FR14) · 800 saídas esperando o papel ·
    ≥ 900 R-FAM.
  Até `POR_TIPO` itens de cada faixa; o mesmo pedido não aparece em duas.
* `_gz_o_que_fazer_ordenado(unidade, limite)`: ordenado, tom da lista branca, cortado.
* As linhas das filas ganham as chaves do visual novo (iniciais, prazo em 2 linhas, situação,
  número errado) e o resultado da busca, o `vinculo_id` (o R-FAM liga o "Ver a família").

Tudo é leitura, dentro da porta (`_gz_ambiente`, `sudo`, domínio da unidade).
"""
import re
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro

from .consultas import FILTROS_ABA, ha_quanto
from .fr13 import nome_do_dia

AREA = "/recepcao/contratos"
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro")
DIAS_CURTOS = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
TONS = ("perigo", "alerta", "info", "neutro", "ok")
POR_TIPO = 3
SEMANA_DIAS = 7
PARADO_HORAS = 48
#: V3: o selo do aviso na fila "Para conferir" (o texto inteiro fica no title e para o leitor)
AVISO_CURTO_MAX = 40


def aviso_curto(texto):
    """O rótulo curto de um aviso da conferência: o que vem antes do ":" (ou do " (") quando é
    curto ("Nome diferente do cadastro", "Troca de celular a confirmar"); senão, as primeiras
    palavras até AVISO_CURTO_MAX letras, com reticências."""
    texto = " ".join((texto or "").split())
    for corte in (":", " ("):
        if corte in texto:
            antes = texto.split(corte, 1)[0].strip()
            if 0 < len(antes) <= AVISO_CURTO_MAX:
                return antes
    if len(texto) <= AVISO_CURTO_MAX:
        return texto
    curto = texto[:AVISO_CURTO_MAX + 1].rsplit(" ", 1)[0].rstrip(" ,.;") or texto[:AVISO_CURTO_MAX]
    return curto + "…"
def fotos_curto(faltam):
    """V4 (UX-3): o selo curto do que falta de fotos na fila — "Falta a conta de luz", "Falta o
    documento", "Faltam 2 fotos". `faltam`: a lista de `_gz_faltam_fotos_texto` (os rótulos com o
    artigo: "a foto da conta de luz", …). O texto inteiro continua no `title`, para o leitor de tela
    e na ficha."""
    faltam = [f for f in faltam or [] if f]
    if not faltam:
        return ""
    if len(faltam) > 1:
        return "Faltam %d fotos" % len(faltam)
    rotulo = re.sub(r"\s*\(.*?\)", "", faltam[0]).strip()
    rotulo = re.sub(r"^a foto d([ao]) ", r"\1 ", rotulo)
    if rotulo == "documento pedido pela equipe":
        rotulo = "o documento"
    return "Falta %s" % rotulo


#: o teto da conta do "parado há mais de 48 h" (a mesma do Meu dia da FR13)
ESPERANDO_TETO = 500
#: as palavras sem inicial ("Maria da Conceição" → "MC"; o mesmo do avatar da casca)
PARTICULAS = frozenset(("da", "das", "de", "di", "do", "dos", "du", "e", "d"))


def _plural(n, um, varios):
    return um if n == 1 else varios


def iniciais(nome):
    palavras = [p for p in "".join(c if c.isalpha() else " " for c in (nome or "")).split()
                if p.lower() not in PARTICULAS]
    if not palavras:
        return "?"
    return (palavras[0][0] + (palavras[-1][0] if len(palavras) > 1 else "")).upper()


def saudacao(hora):
    if 5 <= hora < 12:
        return "Bom dia"
    if 12 <= hora < 18:
        return "Boa tarde"
    return "Boa noite"


class GzRecepcaoConsultaDia(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    # ── o cabeçalho ─────────────────────────────────────────────────────
    @api.model
    def _gz_dia_local(self, unidade, agora=None):
        agora = agora or fields.Datetime.now()
        return pytz.utc.localize(agora).astimezone(unidade._gz_fuso())

    @api.model
    def _gz_dia_cabecalho(self, unidade, usuario, agora=None):
        """{"data": "Sexta-feira, 13 de novembro", "saudacao": "Bom dia, Ana"} (hora da unidade)."""
        local = self._gz_dia_local(unidade, agora)
        nome = primeiro_nome_seguro(usuario.sudo().name or "")
        return {"data": "%s, %d de %s" % (nome_do_dia(local.weekday()), local.day,
                                          MESES[local.month - 1]),
                "saudacao": "%s, %s" % (saudacao(local.hour), nome) if nome else saudacao(local.hour)}

    # ── os números e a semana ───────────────────────────────────────────
    @api.model
    def _gz_vencem_hoje(self, unidade, agora=None):
        """Os pedidos de "Para conferir" que vencem HOJE (no dia da unidade) — pela MESMA frase da
        linha (`_gz_quando_confere`: "hoje até 17h"), que conta também o prazo de quem não tem
        `prazo_em` gravado (o de `enviada_em`). Sem vencidos; até `ESPERANDO_TETO`."""
        agora = agora or fields.Datetime.now()
        pedidos = self.env["gz.clinica.adesao"].search(
            self._gz_dominio_aba(unidade, "conferir", agora=agora) & ~self._gz_dom_vencido(agora),
            order=self.ORDEM_ABA["conferir"], limit=ESPERANDO_TETO)
        return pedidos.filtered(lambda p: p._gz_quando_confere(agora).startswith("hoje "))

    @api.model
    def _gz_esperando_parados(self, unidade, agora=None):
        """Os pedidos do "Esperando" sem movimento há mais de 48 h (a conta da FR13)."""
        agora = agora or fields.Datetime.now()
        limite = agora - timedelta(hours=PARADO_HORAS)
        pedidos = self.env["gz.clinica.adesao"].search(
            self._gz_dominio_aba(unidade, "esperando", agora=agora),
            order=self.ORDEM_ABA["esperando"], limit=ESPERANDO_TETO)
        return pedidos.filtered(lambda p: (p._gz_parado_movimentacao() or agora) < limite)

    @api.model
    def _gz_aprovados_desde(self, unidade, agora=None):
        """Os aprovados da semana (os 7 dias locais até hoje) e o início dela (data local)."""
        local = self._gz_dia_local(unidade, agora)
        inicio = local.date() - timedelta(days=SEMANA_DIAS - 1)
        inicio_utc = unidade._gz_fuso().localize(datetime.combine(inicio, time())) \
            .astimezone(pytz.utc).replace(tzinfo=None)
        pedidos = self.env["gz.clinica.adesao"].search(
            [("company_id", "=", unidade.id), ("estado", "=", "concluida"),
             ("concluida_em", ">=", inicio_utc)])
        return pedidos, inicio

    @api.model
    def _gz_dia(self, unidade, contadores=None, agora=None):
        """{"kpis": [4], "semana": [7], "semana_titulo", "semana_total"} — os KPIs nunca levam
        `data-gz-dia` (os três links do texto da FR13 são outros)."""
        agora = agora or fields.Datetime.now()
        Adesao = self.env["gz.clinica.adesao"]
        contadores = contadores or self._gz_contadores(unidade)
        conferir = contadores.get("conferir", 0)
        vencidos = Adesao.search_count(self._gz_dominio_aba(unidade, "conferir", "vencidos", agora=agora))
        hoje = len(self._gz_vencem_hoje(unidade, agora))
        partes = []
        if hoje:
            partes.append("%d %s hoje" % (hoje, _plural(hoje, "vence", "vencem")))
        if vencidos:
            partes.append("%d %s" % (vencidos, _plural(vencidos, "vencido", "vencidos")))
        d_conferir = " · ".join(partes) or ("No prazo" if conferir else "Nada para conferir")
        esperando = contadores.get("esperando", 0)
        parados = len(self._gz_esperando_parados(unidade, agora)) if esperando else 0
        d_esperando = ("%d %s há mais de 48 h" % (parados, _plural(parados, "parado", "parados"))
                       if parados else ("Nenhum parado há mais de 48 h" if esperando
                                        else "Ninguém esperando"))
        ligar = contadores.get("ligar", 0)
        falhas = Adesao.search_count(self._gz_dominio_aba(unidade, "ligar", agora=agora)
                                     & Domain("aviso_falhou", "=", True)) if ligar else 0
        # V7: a conferência vencida também está no "Ligar" (conta à parte, sem a mensagem que falhou)
        conferencias = Adesao.search_count(self._gz_dominio_aba(unidade, "ligar", agora=agora)
                                           & self._gz_dom_ligar_conferencia(unidade, agora)
                                           & Domain("aviso_falhou", "=", False)) if ligar else 0
        atrasados = ligar - falhas - conferencias
        partes = []
        if falhas:
            partes.append("%d %s" % (falhas, _plural(falhas, "mensagem não chegou",
                                                     "mensagens não chegaram")))
        if atrasados:
            partes.append("%d %s" % (atrasados, _plural(atrasados, "atrasado", "atrasados")))
        if conferencias:
            partes.append("%d %s" % (conferencias, _plural(conferencias, "conferência vencida",
                                                             "conferências vencidas")))
        d_ligar = " · ".join(partes) or "Nenhuma ligação pendente"
        aprovados, inicio = self._gz_aprovados_desde(unidade, agora)
        incluidos = len(aprovados.dependente_ids.filtered(lambda l: l.situacao == "incluido"))
        d_aprovados = ("%d %s" % (incluidos, _plural(incluidos, "dependente incluído",
                                                     "dependentes incluídos"))
                       if incluidos else ("Nenhum dependente incluído" if aprovados
                                          else "Nenhum nestes 7 dias"))
        kpis = [
            {"chave": "conferir", "rotulo": "Para conferir", "n": conferir, "detalhe": d_conferir,
             "tom": "acao", "icone": "conferir", "url": AREA + "?aba=conferir"},
            {"chave": "esperando", "rotulo": "Esperando o associado", "n": esperando,
             "detalhe": d_esperando, "tom": "info", "icone": "relogio",
             "url": AREA + "?aba=esperando"},
            {"chave": "ligar", "rotulo": "Ligar hoje", "n": ligar, "detalhe": d_ligar,
             "tom": "alerta", "icone": "telefone", "url": AREA + "?aba=ligar"},
            {"chave": "aprovados", "rotulo": "Aprovados na semana", "n": len(aprovados),
             "detalhe": d_aprovados, "tom": "ok", "icone": "concluido",
             "url": AREA + "?aba=resolvidos&filtro=aprovados"},
        ]
        fuso = unidade._gz_fuso()
        por_dia = {}
        for pedido in aprovados:
            dia = pytz.utc.localize(pedido.concluida_em).astimezone(fuso).date()
            por_dia[dia] = por_dia.get(dia, 0) + 1
        dias = [inicio + timedelta(days=i) for i in range(SEMANA_DIAS)]
        maior = max([por_dia.get(dia, 0) for dia in dias] + [1])
        semana = []
        for dia in dias:
            n = por_dia.get(dia, 0)
            altura = max(round(100 * n / maior), 2)
            hoje_ = dia == dias[-1]
            semana.append({
                "rotulo": DIAS_CURTOS[dia.weekday()], "n": n, "altura": altura, "y": 100 - altura,
                "hoje": hoje_,
                "leitor": "%s, %d/%d%s: %s" % (nome_do_dia(dia.weekday()).lower(), dia.day, dia.month,
                                               " (hoje)" if hoje_ else "",
                                               ("%d %s" % (n, _plural(n, "aprovado", "aprovados")))
                                               if n else "nenhum")})
        primeiro, ultimo = dias[0], dias[-1]
        if primeiro.month == ultimo.month:
            periodo = "%d a %d de %s" % (primeiro.day, ultimo.day, MESES[ultimo.month - 1])
        else:
            periodo = "%d de %s a %d de %s" % (primeiro.day, MESES[primeiro.month - 1], ultimo.day,
                                               MESES[ultimo.month - 1])
        return {"kpis": kpis, "semana": semana, "semana_total": len(aprovados),
                "semana_titulo": "%s · %s · contratos aprovados por dia" % (
                    unidade._gz_adesao_nome_unidade(), periodo)}

    # ── "O que fazer agora" ─────────────────────────────────────────────
    @api.model
    def _gz_item_pedido(self, pedido, ordem, tom, selo, titulo, detalhe, url=None, form=None):
        return {"ordem": ordem, "tom": tom, "selo": selo, "titulo": titulo, "detalhe": detalhe,
                "url": url, "form": form, "pedido_id": pedido.id if pedido else False}

    @api.model
    def _gz_o_que_fazer(self, unidade):
        itens = list(super()._gz_o_que_fazer(unidade))
        if not unidade:
            return itens
        Adesao = self.env["gz.clinica.adesao"]
        agora = fields.Datetime.now()
        usados = set()

        def pedidos(dominio, ordem=None, limite=POR_TIPO):
            achados = Adesao.search(Domain("id", "not in", list(usados)) & dominio,
                                    order=ordem or self.ORDEM_ABA["conferir"], limit=limite)
            usados.update(achados.ids)
            return achados

        def detalhe(pedido, *extra):
            return " · ".join(x for x in (self._gz_tipo(pedido), self._gz_quantos_dependentes(pedido),
                                          pedido.name or "") + extra if x)

        vencidos_d = self._gz_dominio_aba(unidade, "conferir", "vencidos", agora=agora)
        for pedido in pedidos(vencidos_d):
            prazo = pedido.prazo_em if pedido.prazo_em and pedido.prazo_em <= agora else None
            quando = ha_quanto(prazo, agora) if prazo else ""
            itens.append(self._gz_item_pedido(
                pedido, 100, "perigo", "Vencido", "Conferir %s" % self._gz_nome(pedido),
                detalhe(pedido, ("venceu %s" % quando) if quando else ""),
                url=AREA + "/pedido/%d" % pedido.id))
        resto = Adesao.search_count(vencidos_d & Domain("id", "not in", list(usados)))
        if resto:
            itens.append(self._gz_item_pedido(
                None, 150, "perigo", "Vencidos", "E mais %d %s" % (
                    resto, _plural(resto, "pedido vencido", "pedidos vencidos")),
                "Abra a lista dos vencidos", url=AREA + "?aba=conferir&filtro=vencidos"))
        for pedido in pedidos(Domain("id", "in", self._gz_vencem_hoje(unidade, agora).ids)):
            quando = pedido._gz_quando_confere(agora)
            itens.append(self._gz_item_pedido(
                pedido, 200, "alerta", "Vence hoje", "Conferir %s" % self._gz_nome(pedido),
                detalhe(pedido, quando.replace("hoje ", "", 1)), url=AREA + "/pedido/%d" % pedido.id))
        # V4 (UX-3): "Faltam fotos" é o nome único (o do chip da fila); 2 ou mais pedidos viram UMA
        # linha que abre a fila filtrada (o mesmo título repetido não ajuda a escolher)
        fotos_d = Domain("id", "not in", list(usados)) & self._gz_dominio_aba(
            unidade, "conferir", "fotos", agora=agora)
        sem_foto = Adesao.search(fotos_d, order=self.ORDEM_ABA["conferir"], limit=2)
        if len(sem_foto) == 1:
            pedido = sem_foto
            usados.add(pedido.id)
            faltam = self._gz_faltam_fotos_texto(pedido)
            nome = self._gz_nome(pedido)
            # os rótulos já vêm com o artigo ("a foto da conta de luz"); o pedido da equipe, não
            if faltam == ["documento pedido pela equipe"]:
                titulo = "Pedir o documento de %s" % nome
            else:
                titulo = "Pedir %s de %s" % (" e ".join(faltam) or "a foto", nome)
            itens.append(self._gz_item_pedido(
                pedido, 300, "alerta", "Faltam fotos", titulo,
                "%s · peça pelo WhatsApp ou suba a foto na ficha" % (pedido.name or ""),
                url=AREA + "/pedido/%d" % pedido.id))
        elif sem_foto:
            quantos = Adesao.search_count(fotos_d)
            itens.append(self._gz_item_pedido(
                None, 300, "alerta", "Faltam fotos", "%d pedidos sem foto" % quantos,
                "Peça pelo WhatsApp ou suba a foto na ficha",
                url=AREA + "?aba=conferir&filtro=fotos"))
        for pedido in pedidos(self._gz_dominio_aba(unidade, "ligar", agora=agora),
                              ordem=self.ORDEM_ABA["ligar"]):
            linha = self._gz_linha_ligar(pedido, agora, None)
            itens.append(self._gz_item_pedido(
                pedido, 400, "info", "Ligar", "Ligar para %s" % linha["nome"],
                " · ".join(x for x in (linha["motivo"], linha["numero"]) if x),
                # a tela Ligar abre por POST só com o CSRF (como o botão da fila)
                form={"action": AREA + "/pedido/%d/telefone" % pedido.id, "botao": "Ligar",
                      "sem_ato": True}))
        papel = Domain("company_id", "=", unidade.id) & Adesao._gz_rc_dominio_aguarda_papel() \
            & Domain("estado", "not in", ("concluida", "cancelada"))
        for pedido in pedidos(papel, ordem=self.ORDEM_ABA["esperando"]):
            itens.append(self._gz_item_pedido(
                pedido, 500, "info", "Papel", "Anexar o termo assinado de %s" % self._gz_nome(pedido),
                " · ".join(x for x in (pedido.name or "", ha_quanto(
                    pedido._gz_parado_movimentacao(), agora)) if x),
                url=AREA + "/contrato/%d" % pedido.id))
        parados = [p for p in self._gz_esperando_parados(unidade, agora) if p.id not in usados]
        for pedido in parados[:POR_TIPO]:
            usados.add(pedido.id)
            itens.append(self._gz_item_pedido(
                pedido, 600, "neutro", "Lembrete", "Reenviar o link para %s" % self._gz_nome(pedido),
                "Esperando %s" % (ha_quanto(pedido._gz_parado_movimentacao(), agora) or "há mais de 48 h"),
                url=AREA + "/pedido/%d" % pedido.id))
        lembretes = self._gz_lembretes_cooperativa(unidade)
        for lem in lembretes["itens"]:
            textos = lem["textos"] or [""]
            # V4 (dono, 09/11 19:04): a pergunta única "Já enviou?" (a recepção avisa; "Sim")
            itens.append({"ordem": 700, "tom": "alerta", "selo": "Cooperativa", "titulo": textos[0],
                          "detalhe": " · ".join(textos[1:] + [lem["nome"], lem["numero"],
                                                              "A recepção avisa. Já enviou?"]),
                          "url": None, "pedido_id": lem["id"],
                          "form": {"action": AREA + "/pedido/%d/cooperativa_avisada" % lem["id"],
                                   "botao": "Sim"}})
        # Correção 1 da obra 0512 (REV-1, ajuste 2): a cooperativa cancelou e a pessoa ainda está
        # ativa — as divergências ABERTAS da unidade (a lista do núcleo, `_gz_divergencias_abertas`)
        # com o link da família e o "Marcar resolvida" (a gravação do núcleo, `_gz_marcar_resolvida`)
        divergencias = self.env["gz.clinica.convenio.remessa.linha"]._gz_divergencias_abertas(
            unidade)
        Familia = self.env["gz.recepcao.familia"]
        for linha in divergencias[:POR_TIPO]:
            nome = linha.carteirinha_id.paciente_id.name or linha.nome or ""
            itens.append({"ordem": 760, "tom": "perigo", "selo": "Cooperativa",
                          "titulo": "A cooperativa cancelou %s, que ainda está ativo(a) aqui" % nome,
                          "detalhe": "Remessa %s de %s · fale com o titular e resolva pelo termo"
                                     % (linha.competencia or "", linha.cooperativa_id.name or ""),
                          "url": Familia._gz_url(linha.carteirinha_id) or None,
                          "pedido_id": False,
                          "form": {"action": AREA + "/remessa/%d/resolvida" % linha.id,
                                   "botao": "Marcar resolvida", "volta": "lista"}})
        if len(divergencias) > POR_TIPO:
            resto = len(divergencias) - POR_TIPO
            itens.append({"ordem": 769, "tom": "perigo", "selo": "Cooperativa",
                          "titulo": "E mais %d %s da cooperativa" % (
                              resto, _plural(resto, "divergência", "divergências")),
                          "detalhe": "Resolva as de cima: as próximas aparecem aqui.",
                          "url": None, "form": None, "pedido_id": False})
        saidas = self.env["gz.recepcao.saida"]._gz_resumo(unidade)
        for sd in saidas["cooperativa"]:
            itens.append({"ordem": 750, "tom": "alerta", "selo": "Cooperativa",
                          "titulo": "Lembrete: avise a cooperativa — %s" % sd["texto"],
                          "detalhe": " · ".join(x for x in (sd["nome"], sd["numero"],
                                                            "A recepção avisa. Já enviou?") if x),
                          "url": None, "pedido_id": False,
                          "form": {"action": AREA + "/saida/%d/cooperativa" % sd["id"],
                                   "botao": "Sim", "volta": "lista"}})
        if saidas["aguardando"]:
            n = saidas["aguardando"]
            itens.append({"ordem": 800, "tom": "info", "selo": "Papel",
                          "titulo": "%d %s de exclusão ou cancelamento esperando o papel assinado" % (
                              n, _plural(n, "termo", "termos")),
                          "detalhe": "Quando a pessoa vier, anexe o termo assinado",
                          "url": AREA + "/alterar", "form": None, "pedido_id": False})
        return itens

    @api.model
    def _gz_o_que_fazer_ordenado(self, unidade, limite=12):
        """(itens, quantos ficaram de fora): por `ordem`; tom fora da lista branca vira "neutro".
        O lembrete da cooperativa (ordem 700–799, com "Já avisei") nunca é cortado."""
        itens = sorted(self._gz_o_que_fazer(unidade), key=lambda item: item.get("ordem") or 0)
        for item in itens:
            if item.get("tom") not in TONS:
                item["tom"] = "neutro"
        fixos = [i for i in itens if 700 <= (i.get("ordem") or 0) < 800]
        outros = [i for i in itens if i not in fixos]
        vagas = max(limite - len(fixos), 0)
        mostrados = [i for i in itens if i in fixos or i in outros[:vagas]]
        return mostrados, len(itens) - len(mostrados)

    @api.model
    def _gz_divergencia_da_unidade(self, unidade, linha_id):
        """A divergência aberta `linha_id` SE ela é desta unidade (a porta: de outra unidade, já
        resolvida ou forjada, vazio)."""
        abertas = self.env["gz.clinica.convenio.remessa.linha"]._gz_divergencias_abertas(unidade)
        return abertas.filtered(lambda linha: linha.id == linha_id)

    # ── as linhas das filas no visual novo ──────────────────────────────
    @api.model
    def _gz_contagem_filtros(self, unidade, aba):
        """{filtro: quantos} dos chips da aba (a mesma conta da lista)."""
        Adesao = self.env["gz.clinica.adesao"]
        agora = fields.Datetime.now()
        return {chave: Adesao.search_count(self._gz_dominio_aba(unidade, aba, chave, agora=agora))
                for chave, _rotulo in FILTROS_ABA.get(aba, ())}

    def _gz_linha_conferir(self, pedido, agora, novo_desde):
        linha = super()._gz_linha_conferir(pedido, agora, novo_desde)
        vencido = linha["prazo_cls"] == "gz-sla-atraso"
        if vencido:
            prazo = pedido.prazo_em if pedido.prazo_em and pedido.prazo_em <= agora else None
            linha.update(prazo_tit="Vencido", prazo_tom="perigo",
                         prazo_det=ha_quanto(prazo or pedido.enviada_em, agora))
        else:
            quando = pedido._gz_quando_confere(agora)
            hoje = quando.startswith("hoje ")
            linha.update(prazo_tit="Vence hoje" if hoje else "No prazo",
                         prazo_tom="alerta" if hoje else "",
                         prazo_det=quando[len("hoje "):] if hoje else quando)
        linha["iniciais"] = iniciais(linha["nome"])
        # V3 (dono, 09/11): cada aviso vira um selo curto na linha; o texto inteiro fica no `title`
        # e para o leitor de tela (e, sempre, na ficha)
        linha["avisos"] = [{"curto": aviso_curto(texto), "texto": texto}
                           for texto in linha.get("alertas") or []]
        # V4 (UX-3): o selo curto na fila ("Falta a conta de luz" / "Faltam 2 fotos")
        linha["faltam_curto"] = fotos_curto(self._gz_faltam_fotos_texto(pedido)) \
            if linha["faltam"] else ""
        if linha["faltam"]:
            linha.update(situacao="Falta: %s" % linha["faltam"], situacao_tom="alerta")
        else:
            linha.update(situacao="Pronto", situacao_tom="ok")
        return linha

    def _gz_linha_esperando(self, pedido, agora, novo_desde):
        linha = super()._gz_linha_esperando(pedido, agora, novo_desde)
        linha["iniciais"] = iniciais(linha["nome"])
        # item 13 (R-SEG): o número marcado como errado — nada de "Reenviar"; o contato muda antes
        linha["numero_errado"] = ""
        linha["contato_url"] = ""
        if not linha.get("papel") and pedido._gz_numero_bloqueado():
            contato = self._gz_ficha_extra(pedido).get("contato") or {}
            linha.update(reenviar=False, numero_errado=contato.get("numero_errado") or
                         "Número marcado como errado. Atualize o contato para reenviar.",
                         contato_url=contato.get("url") or "")
        return linha

    def _gz_linha_ligar(self, pedido, agora, novo_desde):
        linha = super()._gz_linha_ligar(pedido, agora, novo_desde)
        linha["iniciais"] = iniciais(linha["nome"])
        return linha

    def _gz_linha_resolvidos(self, pedido, agora, novo_desde):
        linha = super()._gz_linha_resolvidos(pedido, agora, novo_desde)
        linha["iniciais"] = iniciais(linha["nome"])
        if pedido.estado == "concluida":
            assinado = pedido._gz_rc_do_editar() and pedido._gz_rc_so_aditivo()
            desfeita = linha.get("saida_desfeita") or {}
            if desfeita:
                # obra 0512 (B2): o "Desfazer a saída" do gestor depois da exclusão assinada
                parte = desfeita["desfeitas"] < desfeita["pessoas"]
                linha.update(situacao="Saída desfeita em parte" if parte else "Saída desfeita",
                             tom="neutro")
            else:
                linha.update(situacao="Assinado" if assinado else "Aprovado", tom="ok")
        elif pedido.gz_rc_suspeita_em:
            linha.update(situacao="Bloqueado", tom="perigo")
        else:
            linha.update(situacao="Encerrado", tom="neutro")
        return linha

    # ── a busca ─────────────────────────────────────────────────────────
    @api.model
    def _gz_resultado_vinculo(self, vinculo, pedido):
        resultado = super()._gz_resultado_vinculo(vinculo, pedido)
        titular = vinculo if vinculo.tipo_titularidade == "titular" else \
            self.env["gz.recepcao.relatorio"]._gz_vinculo_titular(vinculo.convenio_id,
                                                                  vinculo.titular_id)
        resultado.update(iniciais=iniciais(resultado["nome"]), vinculo_id=titular.id or False,
                         e_titular=vinculo.tipo_titularidade == "titular")
        return resultado

    @api.model
    def _gz_resultado_pedido(self, pedido):
        resultado = super()._gz_resultado_pedido(pedido)
        resultado.update(iniciais=iniciais(resultado["nome"]),
                         vinculo_id=pedido.titular_vinculo_id.id or False, e_titular=True)
        return resultado

