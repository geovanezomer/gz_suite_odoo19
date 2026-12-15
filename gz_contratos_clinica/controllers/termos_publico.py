# -*- coding: utf-8 -*-
"""Página dos termos assinados da unidade, por token: /gz/termos/<token> → sessão → painel.

Para a secretária sem usuário no Odoo (decisao_admin §2.7, §2.10; decisões do dono 2 e 3). Os
PDFs têm CPF, nascimento e UC da família inteira: cada rota aqui devolve dado SÓ com sessão de um
link válido, e a resposta de "não" é sempre a mesma página neutra (404), exista o link ou não.

- **Token só na entrada.** `/gz/termos/<token>` confere a impressão, grava na sessão o id do link
  e a impressão atual e redireciona (303) para `/gz/termos/painel`: o token sai da barra de
  endereço, do histórico, do `Referer` e dos logs das rotas seguintes. Toda requisição revalida o
  link (ativo, no prazo, impressão da sessão = a do registro): revogar ou gerar outro endereço
  derruba na hora quem está com a página aberta.
- **Só as unidades do link** (`gz.termo.link._gz_dominio_termos`, sempre em `sudo`, nunca com as
  empresas da sessão). Download só por `/gz/termos/painel/pdf/<id>`, conferido contra o MESMO
  domínio, com os bytes exatos do PDF final, registrado aqui e na trilha do `gz_sign` — nunca por
  `/web/content` nem por token de anexo (que não expira nem respeita a revogação).
- **Link de várias unidades** (PAR2): o seletor "Unidade" ("Todas as unidades" + cada unidade do
  link) filtra as duas abas e os contadores e passa de um formulário para o outro como a busca e
  o período. Só aceita unidade DO LINK: valor forjado é ignorado (volta "todas", nunca amplia).
  Com uma unidade só, a página é a de antes (sem seletor, sem coluna "Unidade").
- **Robôs** de pré-visualização (WhatsApp, e-mail, antivírus; critério do `gz_sign`) recebem a
  página neutra sem consultar o token e sem registro. **10 recusas do IP em 15 min** NA ENTRADA
  pelo token → 429 sem consultar o token nem gravar. As recusas de dentro de uma sessão aberta
  (id fora do link, link revogado com a página aberta) vão para o registro com `na_sessao` e
  contam no teto da hora do link, não no bloqueio do IP: na clínica, todas as recepções saem
  pelo mesmo IP (onda c1, 17/10/2026). **60 ações por hora** por link (downloads, reenvios,
  WhatsApp e, desde a PAR2, recusas de id fora do link) → 429, registro `limite` (os 10
  primeiros da hora) e um aviso por dia a quem gerou o link.
- **Sem CPF na tela.** A busca aceita CPF completo, mas a página nunca o devolve (nem no campo de
  busca); o formulário da própria página é POST, para o CPF não ir para o endereço nem para o log
  de acesso do servidor.
- `website=False` e layout próprio (sem `website.layout`: nada de rastreador, cookies, menu,
  recurso externo); cabeçalhos `no-store`, `noindex`, `no-referrer`, sem moldura.
- **FD1 (entrega 1710d): a aba dos parados como extensão do CRM.** A faixa do gargalo filtra pelo
  estágio (`estagio`: só um id da faixa; o que não é dela é ignorado, nunca amplia) e cada linha
  ganha o ícone "Notas e histórico": `GET /gz/termos/painel/notas/<ref>` (com `?fragmento=1`, só o
  painel, para o JS; sem, a página inteira, que funciona sem JS) e `POST` na mesma rota (grava a
  anotação, com CSRF). `ref` é a referência TIPADA da linha (`p<id>` pedido, `l<id>` lead do CRM),
  conferida aqui (`^[pl][0-9]{1,9}$`) e resolvida pelo autoatendimento, sempre pelas unidades do
  link. Abrir o painel tem teto próprio (300 por hora, `viu_notas`); gravar conta no teto das ações
  (`anotou`). O WhatsApp do lead tem rota própria (`/gz/termos/painel/whatsapp/lead/<id>`); a do
  pedido continua a mesma.
- **FG1 (entrega 1910b): WhatsApp e Notas na aba dos assinados.** Ao lado do "Baixar PDF", o botão
  WhatsApp (`/gz/termos/painel/whatsapp/termo/<id>`: 303 para o wa.me, o número nunca no HTML) e o
  ícone das Notas — o MESMO painel, rota e regras da aba dos parados, com a referência `t<id>` (o
  termo). Só o termo que a aba mostraria àquele link (`gz.termo.link._gz_termo_da_aba`); o resto, a
  página neutra e o "Recusado". Os ganchos `_gz_assinados_*` são do autoatendimento: sem ele, a
  coluna é só o "Baixar PDF" de sempre. Download, hash e verificação não mudam.
"""
import base64
import hmac
import re
from collections import Counter
from datetime import datetime, timedelta

from odoo import fields, http
from odoo.http import content_disposition, request

from odoo.addons.gz_sign.controllers.main import GzSignPortal

from ..models.termo_link import (DOWNLOADS_POR_HORA, EFEITOS_PAGINA,
                                 LIMITES_REGISTRADOS_POR_HORA, NOTA_MAX, NOTAS_POR_HORA)


CABECALHOS_PRIVADOS = (
    ("Cache-Control", "no-store, max-age=0"),
    ("Pragma", "no-cache"),
    ("X-Robots-Tag", "noindex, nofollow, noarchive"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"),
)
POR_PAGINA = 50
#: Teto do número da página antes de qualquer consulta (onda c1, Q2): `?p=` enorme virava um OFFSET
#: fora do bigint (500). Depois do teto, a página ainda vai para a ÚLTIMA que existe.
PAGINA_MAXIMA = 100000
PERIODOS = [("7", "7 dias"), ("30", "30 dias"), ("mes", "Este mês"),
            ("mes_anterior", "Mês passado"), ("livre", "Escolher datas")]
#: Cada aba tem o seu padrão (onda c1, M2): os assinados, os últimos 30 dias; os parados, TODOS —
#: o parado antigo é justamente o que precisa aparecer, e o período vira filtro opcional.
PERIODO_PADRAO = {"assinados": "30", "parados": "todos"}
PERIODOS_PARADOS = [("todos", "Todos")] + PERIODOS
JANELA_MAXIMA_DIAS = 366
#: Id de unidade no seletor: só dígitos ASCII (onda c1, Q1: `str.isdigit()` aceita "²", que o
#: `int()` recusa — era 500).
ID_UNIDADE = re.compile(r"[0-9]{1,9}")
#: A referência tipada de uma linha (FD1): "p<id>" pedido, "l<id>" lead do CRM (aba dos parados);
#: FG1, "t<id>" o termo da aba dos assinados.
REF_LINHA = re.compile(r"[plt][0-9]{1,9}")
#: O filtro "Todos" da faixa do gargalo (FD1): limpa o estágio escolhido.
ESTAGIO_TODOS = "todos"
TIPOS = {"adesao": "Adesão", "inclusao": "Inclusão", "exclusao": "Exclusão",
         "cancelamento": "Cancelamento"}
SITUACOES = {"conferencia": "Em conferência", "aprovado": "Aprovado",
             "nao_aprovado": "Não aprovado"}
CHAVE_SESSAO = "gz_termos"


def _cpf_completo(texto):
    """A busca é por CPF completo? (11 dígitos, só com pontuação de CPF)."""
    texto = (texto or "").strip()
    return bool(texto) and len(re.sub(r"\D", "", texto)) == 11 and bool(
        re.fullmatch(r"[\d.\-\s/]+", texto))


class GzTermosPublico(http.Controller):

    # ── utilidades ─────────────────────────────────────────────────────
    @staticmethod
    def _gz_robo():
        """O critério do portal de assinatura (`GzSignPortal.ROBOS`): HEAD, navegador vazio ou
        conhecido de pré-visualização/raspagem."""
        pedido_http = request.httprequest
        if pedido_http.method == "HEAD":
            return True
        agente = pedido_http.headers.get("User-Agent") or ""
        return not agente or bool(GzSignPortal.ROBOS.search(agente))

    @staticmethod
    def _gz_privado(resposta):
        for nome, valor in CABECALHOS_PRIVADOS:
            resposta.headers[nome] = valor
        return resposta

    def _gz_neutro(self, status=404, motivo=None):
        """A MESMA página para qualquer "não": não revela se o link existiu, de quem é ou de
        que unidade."""
        return self._gz_privado(request.render(
            "gz_contratos_clinica.termos_indisponivel",
            {"motivo": motivo or "Este link não está ativo. Peça um link novo a quem enviou."},
            status=status))

    @staticmethod
    def _gz_log():
        return request.env["gz.termo.link.log"].sudo()

    def _gz_link_da_sessao(self):
        """O link da sessão, revalidado AGORA (ativo, no prazo, impressão igual à do registro)."""
        dados = request.session.get(CHAVE_SESSAO)
        if not isinstance(dados, dict) or not isinstance(dados.get("id"), int):
            return None
        link = request.env["gz.termo.link"].sudo().with_context(active_test=False).browse(
            dados["id"]).exists()
        impressao = dados.get("h")
        if link and isinstance(impressao, str) and link._gz_valido() and \
                hmac.compare_digest(link.token_hash or "", impressao):
            return link.with_context(active_test=True)
        request.session.pop(CHAVE_SESSAO, None)
        if link:
            # Revogado, vencido ou endereço trocado no meio da sessão: recusa DA SESSÃO (não conta
            # no bloqueio do IP da entrada).
            self._gz_log()._gz_registrar(link, "negado", na_sessao=True)
        return None

    # ── entrada ─────────────────────────────────────────────────────────
    @http.route("/gz/termos/<string:token>", type="http", auth="public", website=False,
                sitemap=False, methods=["GET"])
    def gz_termos_entrar(self, token, **kw):
        if self._gz_robo():
            # O robô não é a secretária: nem consulta o link, nem registra "abriu".
            return self._gz_neutro()
        Log = self._gz_log()
        if Log._gz_ip_bloqueado(request.httprequest.remote_addr):
            return self._gz_neutro(429, "Muitas tentativas. Aguarde alguns minutos e tente de novo.")
        Link = request.env["gz.termo.link"].sudo()
        link = Link._gz_por_token(token)
        if not link:
            Log._gz_registrar(Link._gz_por_impressao_qualquer(token), "negado")
            return self._gz_neutro()
        request.session[CHAVE_SESSAO] = {"id": link.id, "h": link.token_hash}
        Log._gz_registrar(link, "abriu")
        return self._gz_privado(request.redirect("/gz/termos/painel", code=303))

    @http.route("/gz/termos/sair", type="http", auth="public", website=False, sitemap=False,
                methods=["GET"])
    def gz_termos_sair(self, **kw):
        request.session.pop(CHAVE_SESSAO, None)
        return self._gz_neutro(200, "Você saiu. Para entrar de novo, abra o seu link.")

    # ── painel ──────────────────────────────────────────────────────────
    @staticmethod
    def _gz_unidade(link, valor):
        """A unidade escolhida no seletor (PAR2): uma das do link, ou vazio = todas.

        Só vale com mais de uma unidade no link. Valor que não é unidade do link (outra empresa,
        texto, negativo) é IGNORADO — volta "todas as unidades" do link: o seletor filtra, nunca
        amplia."""
        unidades = link._gz_unidades()
        if len(unidades) < 2 or not isinstance(valor, str) or \
                not ID_UNIDADE.fullmatch(valor.strip()):
            return unidades.browse()
        escolhida = int(valor.strip())
        return unidades.filtered(lambda empresa: empresa.id == escolhida)

    @staticmethod
    def _gz_periodo_na_aba(periodo, aba, trocou=False):
        """O período pedido para a aba `aba`. Ao TROCAR de aba, o padrão de uma vira o padrão da
        outra (30 dias dos assinados ↔ todos os parados); um período escolhido (7 dias, este mês,
        datas) passa junto, como a busca. Na mesma aba, vale o que veio."""
        if trocou:
            outra = "assinados" if aba == "parados" else "parados"
            if not periodo or periodo == PERIODO_PADRAO[outra]:
                return PERIODO_PADRAO[aba]
        return periodo

    def _gz_periodo(self, link, periodo, de, ate, aba="assinados"):
        """(periodo, de, ate) em datas locais do link; janela de no máximo 366 dias. Na aba dos
        parados há também "todos" (de e ate vazios), o padrão dela."""
        hoje = datetime.now(link._gz_fuso_link()).date()
        opcoes = PERIODOS_PARADOS if aba == "parados" else PERIODOS
        chaves = [chave for chave, _rotulo in opcoes]
        periodo = periodo if periodo in chaves else PERIODO_PADRAO.get(aba, "30")
        if periodo == "todos":
            return periodo, None, None
        if periodo == "7":
            return periodo, hoje - timedelta(days=6), hoje
        if periodo == "mes":
            return periodo, hoje.replace(day=1), hoje
        if periodo == "mes_anterior":
            fim = hoje.replace(day=1) - timedelta(days=1)
            return periodo, fim.replace(day=1), fim
        if periodo == "livre":
            try:
                ate_d = fields.Date.to_date(ate) if ate else hoje
            except ValueError:
                ate_d = hoje
            try:
                de_d = fields.Date.to_date(de) if de else ate_d - timedelta(days=29)
            except ValueError:
                de_d = ate_d - timedelta(days=29)
            ate_d = ate_d or hoje
            de_d = de_d or ate_d - timedelta(days=29)
            if de_d > ate_d:
                de_d, ate_d = ate_d, de_d
            if (ate_d - de_d).days >= JANELA_MAXIMA_DIAS:
                de_d = ate_d - timedelta(days=JANELA_MAXIMA_DIAS - 1)
            return periodo, de_d, ate_d
        return "30", hoje - timedelta(days=29), hoje

    def _gz_linhas(self, link, contratos, rotulos=None):
        """As linhas da aba dos assinados. `rotulos`: {id da unidade: rótulo} das unidades do
        link (a coluna "Unidade" do link de várias).

        FG1: com o autoatendimento, cada linha ganha "acoes" (o WhatsApp e as Notas do termo, do
        gancho `_gz_assinados_acoes`, mais "id", "titular" e "pdf" da linha); sem ele, None — a
        coluna é só o "Baixar PDF"."""
        info = contratos._gz_termos_pagina_info()
        rotulos = rotulos or {}
        acoes = (link._gz_assinados_acoes(contratos) or {}) if contratos and \
            link._gz_parados_disponivel() else {}
        linhas = []
        for contrato in contratos:
            pedido = contrato.request_id
            dados = info.get(contrato.id) or {}
            situacao = dados.get("situacao") or "conferencia"
            dependentes = sorted(contrato.dependente_vinculo_ids.mapped("paciente_id.name"))
            # FR9: assinado em papel — sem hash nem verificação eletrônica; o papel anexado.
            papel = contrato.assinatura_meio == "papel"
            hash_pdf = "" if papel else (pedido.documento_assinado_hash or "")
            unidade = contrato._gz_termos_pagina_unidade()
            linhas.append({
                "id": contrato.id,
                "data": link._gz_data_local(contrato.data_assinatura, empresa=unidade),
                "unidade": rotulos.get(unidade.id) or link._gz_rotulo_unidade(unidade),
                "numero": contrato.name,
                "tipo": TIPOS.get(contrato.tipo_id.efeito, contrato.tipo_id.name),
                "tipo_chave": contrato.tipo_id.efeito,
                "pedido": dados.get("pedido") or "",
                "titular": contrato.vinculo_id.paciente_id.name or "",
                "dependentes": dependentes[:3],
                "mais": max(len(dependentes) - 3, 0),
                "situacao": situacao,
                "situacao_rotulo": SITUACOES.get(situacao, SITUACOES["conferencia"]),
                "hash": hash_pdf,
                "hash_curto": "%s…%s" % (hash_pdf[:8], hash_pdf[-4:]) if hash_pdf else "",
                "verificar": "/gz/verificar/%s" % pedido.codigo_verificacao
                if pedido.codigo_verificacao and not papel else "",
                "papel": papel,
                "pdf": "/gz/termos/painel/pdf/%s" % contrato.id,
            })
            extra = acoes.get(contrato.id)
            linhas[-1]["acoes"] = dict(extra, id=contrato.id, titular=linhas[-1]["titular"],
                                       pdf=linhas[-1]["pdf"]) if extra else None
        return linhas

    @http.route("/gz/termos/painel", type="http", auth="public", website=False, sitemap=False,
                methods=["GET", "POST"])
    def gz_termos_painel(self, q=None, periodo=None, de=None, ate=None, p=None, aba=None,
                         aba_atual=None, unidade=None, estagio=None, estagio_atual=None,
                         buscar=None, **kw):
        link = self._gz_link_da_sessao()
        if not link:
            return self._gz_neutro()
        # Os botões das abas enviam `aba` (o destino) com `aba_atual` (a de onde veio); os da faixa
        # do gargalo, `estagio` (o escolhido) — o formulário carrega o de antes em `estagio_atual`.
        # FD2 (D1-B3): BUSCAR (o botão, ou Enter na caixa) procura em todos os estágios — o filtro
        # da faixa que valia não esconde o resultado.
        if buscar and not estagio:
            estagio_atual = None
        trocou = bool(aba and aba_atual and aba != aba_atual)
        return self._gz_painel(link, q=q, periodo=periodo, de=de, ate=ate, p=p,
                               aba=aba or aba_atual, unidade=unidade, trocou=trocou,
                               estagio=self._gz_estagio_pedido(estagio, estagio_atual))

    @staticmethod
    def _gz_estagio_pedido(estagio=None, estagio_atual=None):
        """O estágio da faixa do gargalo pedido (FD1): o botão tocado (`estagio`) ou o que já
        valia (`estagio_atual`); "todos" limpa. Só dígitos ASCII chegam ao gancho (como a unidade,
        onda c1 Q1); o gancho ainda confere que é um estágio DA FAIXA — o resto vira "todos"."""
        for valor in (estagio, estagio_atual):
            if not isinstance(valor, str) or not valor.strip():
                continue
            valor = valor.strip()
            if valor == ESTAGIO_TODOS or not ID_UNIDADE.fullmatch(valor):
                return None
            return int(valor)
        return None

    @staticmethod
    def _gz_nomes_completos(unidades, rotulos):
        """{rótulo da coluna "Unidade": nome completo da empresa} para o `title` da célula (FC6).

        Só quando a coluna mostra um nome DIFERENTE do completo (o nome público da unidade, do
        autoatendimento) e o rótulo não se repete entre as unidades do link — com o rótulo igual
        ao nome, o `title` só repetiria o texto; repetido, não se sabe de qual unidade é."""
        repeticoes = Counter(rotulos.values())
        return {rotulos[empresa.id]: empresa.name for empresa in unidades
                if empresa.name and rotulos[empresa.id] != empresa.name
                and repeticoes[rotulos[empresa.id]] == 1}

    @staticmethod
    def _gz_numero_da_pagina(p):
        """O número da página pedido (`?p=`): inteiro de 1 a PAGINA_MAXIMA; o resto, 1."""
        try:
            pagina = int(p or 1)
        except (TypeError, ValueError, OverflowError):
            return 1
        return min(max(pagina, 1), PAGINA_MAXIMA)

    def _gz_painel(self, link, q=None, periodo=None, de=None, ate=None, p=None, aba=None,
                   aviso=None, unidade=None, trocou=False, estagio=None):
        """O painel do link (já validado): a aba dos termos assinados ou, com o autoatendimento
        instalado (`link._gz_parados_disponivel()`), a dos contratos parados (PAR1). A busca, o
        período e a unidade do seletor (PAR2, link de várias unidades) valem nas duas; sem o
        autoatendimento, `aba` é ignorada e a página é a de antes.
        `aviso`: {"tipo": "ok"|"erro", "texto"} — o resultado de um reenvio. `trocou`: veio de
        outra aba (o período padrão de uma vira o da outra, `_gz_periodo_na_aba`).

        Página além do fim (`?p=` enorme ou velho) vai para a ÚLTIMA (onda c1, Q2). `estagio`
        (FD1): o id do estágio da faixa do gargalo (`_gz_estagio_pedido`), só na aba dos parados."""
        busca = (q or "").strip()[:100]
        pagina = self._gz_numero_da_pagina(p)
        com_parados = bool(link._gz_parados_disponivel())
        aba = "parados" if com_parados and aba == "parados" else "assinados"
        periodo, de_d, ate_d = self._gz_periodo(
            link, self._gz_periodo_na_aba(periodo, aba, trocou), de, ate, aba)
        cpf = _cpf_completo(busca)
        unidades = link._gz_unidades()
        escolhida = self._gz_unidade(link, unidade)
        rotulos = {empresa.id: link._gz_rotulo_unidade(empresa) for empresa in unidades}
        valores = {
            "link": link,
            "empresa": unidades[:1],
            "multi": len(unidades) > 1,
            "unidades": [(empresa.id, rotulos[empresa.id]) for empresa in unidades],
            "nomes_unidades": self._gz_nomes_completos(unidades, rotulos),
            "unidade": escolhida.id or "",
            "busca": "" if cpf else busca,
            "busca_cpf": cpf,
            "periodos": PERIODOS_PARADOS if aba == "parados" else PERIODOS,
            "periodo": periodo,
            "de": fields.Date.to_string(de_d) if de_d else "",
            "ate": fields.Date.to_string(ate_d) if ate_d else "",
            "rotulo_periodo": "de %s a %s" % (de_d.strftime("%d/%m/%Y"),
                                              ate_d.strftime("%d/%m/%Y")) if de_d else "",
            "vale_ate": link._gz_data_local(link.expira_em, "%d/%m/%Y"),
            "tipos": ", ".join(TIPOS[efeito] for efeito in EFEITOS_PAGINA),
            "com_parados": com_parados,
            "com_painel": False,
            "aba": aba,
            "aviso": aviso,
            "linhas": [],
            "parados": [],
            "estagios": [],
            "estagio": 0,
        }
        # CPF identifica UMA família: o resultado cabe numa página e não há "próxima" (que teria
        # de carregar o CPF no formulário — e ele não volta para a tela).
        if aba == "parados":
            dados = link._gz_parados_pagina(busca=busca or None, de=de_d, ate=ate_d,
                                            pagina=1 if cpf else pagina, por_pagina=POR_PAGINA,
                                            unidade=escolhida, estagio=estagio)
            itens = dados.get("linhas") or []
            tem_mais = bool(dados.get("tem_mais"))
            # A página que valeu (além do fim: a última — o gancho limita pelo total).
            pagina = dados.get("pagina") or pagina
            total = dados.get("total") or 0
            # FD1: o contador da aba é o total GERAL (sem o filtro do estágio); "Mostrando… de N",
            # o da lista filtrada.
            valores.update(parados=itens, parados_total=dados.get("total_geral", total) or 0,
                           parados_filtrados=total, estagios=dados.get("estagios") or [],
                           estagio=dados.get("estagio") or 0)
        else:
            dominio = link._gz_dominio_termos(busca=busca or None, de=de_d, ate=ate_d,
                                              unidade=escolhida)
            Contrato = request.env["gz.contrato"].sudo().with_context(active_test=False)
            contratos = Contrato.search(
                dominio, order="data_assinatura desc, id desc",
                offset=0 if cpf else (pagina - 1) * POR_PAGINA, limit=POR_PAGINA + 1)
            if not contratos and pagina > 1 and not cpf:
                # Além do fim: a última página que existe (o total só é contado neste caso).
                pagina = max(-(-Contrato.search_count(dominio) // POR_PAGINA), 1)
                contratos = Contrato.search(dominio, order="data_assinatura desc, id desc",
                                            offset=(pagina - 1) * POR_PAGINA,
                                            limit=POR_PAGINA + 1)
            tem_mais = len(contratos) > POR_PAGINA
            contratos = contratos[:POR_PAGINA]
            itens = self._gz_linhas(link, contratos, rotulos)
            valores["linhas"] = itens
            # FG1: o painel das notas (e a coluna "Ações") só com os botões do autoatendimento.
            valores["com_painel"] = any(linha.get("acoes") for linha in itens)
            if com_parados:
                # O contador da aba ao lado, com a mesma busca e unidade, e o período que ela
                # teria ao trocar (o padrão daqui, 30 dias, é "todos" lá) — só o total.
                _p, de_p, ate_p = self._gz_periodo(
                    link, self._gz_periodo_na_aba(periodo, "parados", trocou=True), de, ate,
                    "parados")
                contagem = link._gz_parados_pagina(
                    busca=busca or None, de=de_p, ate=ate_p, pagina=1, por_pagina=0,
                    unidade=escolhida)
                valores["parados_total"] = contagem.get("total_geral",
                                                        contagem.get("total")) or 0
        if busca:
            self._gz_log()._gz_registrar(link, "buscou", empresa=escolhida or None)
        if cpf:
            pagina = 1
        inicio = (pagina - 1) * POR_PAGINA + 1 if itens else 0
        valores.update({
            "pagina": pagina,
            "inicio": inicio,
            "fim": inicio + len(itens) - 1 if itens else 0,
            "tem_mais": tem_mais and not cpf,
            "cpf_com_mais": tem_mais and cpf,
            "anterior": pagina > 1 and not cpf,
        })
        return self._gz_privado(request.render("gz_contratos_clinica.termos_painel", valores))

    # ── aba "Contratos parados" (PAR1) ───────────────────────────────────
    def _gz_link_para_ato(self):
        """O link da sessão para um ato da aba dos parados — ou a resposta de "não": robô (sem
        consultar nem registrar nada), sessão inválida e página sem o autoatendimento (404)."""
        if self._gz_robo():
            return None, self._gz_neutro()
        link = self._gz_link_da_sessao()
        if not link or not link._gz_parados_disponivel():
            return None, self._gz_neutro()
        return link, None

    def _gz_teto_da_hora(self, link, contrato=None, motivo=None):
        """Downloads, reenvios, cliques no WhatsApp e recusas: um teto só por hora (429). O
        "Acima do limite" vai para o registro só nas primeiras vezes da hora (PAR2, P2): quem
        insiste depois do teto recebe o 429 sem a tabela crescer."""
        Log = self._gz_log()
        if Log._gz_atos_na_hora(link) < DOWNLOADS_POR_HORA:
            return None
        if Log._gz_limites_na_hora(link) < LIMITES_REGISTRADOS_POR_HORA:
            Log._gz_registrar(link, "limite", contrato)
        link._gz_avisar_limite()
        return self._gz_neutro(429, motivo or "Limite de ações desta hora atingido. Tente de novo "
                                              "mais tarde ou fale com quem enviou o link.")

    @http.route("/gz/termos/painel/reenviar/<int:registro_id>", type="http", auth="public",
                website=False, sitemap=False, methods=["POST"])
    def gz_termos_reenviar(self, registro_id, q=None, periodo=None, de=None, ate=None, p=None,
                           unidade=None, estagio_atual=None, **kw):
        """"Reenviar link" de um pedido parado: POST com CSRF (como a busca). Quem manda é a fila
        de mensagens do autoatendimento; aqui só o link certo para a etapa, a trava e o
        registro."""
        link, recusa = self._gz_link_para_ato()
        if recusa:
            return recusa
        excesso = self._gz_teto_da_hora(link)
        if excesso:
            return excesso
        resultado = link._gz_parados_reenviar(registro_id)
        if resultado is None:
            # Trocar o id nunca alcança pedido de unidade fora do link: igual a pedido inexistente.
            self._gz_log()._gz_registrar(link, "negado", na_sessao=True)
            return self._gz_neutro()
        if resultado.get("ok"):
            self._gz_log()._gz_registrar(link, "reenviou", registro=resultado.get("registro"),
                                         empresa=resultado.get("empresa"))
        return self._gz_painel(link, q=q, periodo=periodo, de=de, ate=ate, p=p, aba="parados",
                               aviso={"tipo": "ok" if resultado.get("ok") else "erro",
                                      "texto": resultado.get("mensagem") or ""},
                               unidade=unidade,
                               estagio=self._gz_estagio_pedido(estagio_atual=estagio_atual))

    @http.route("/gz/termos/painel/whatsapp/<int:registro_id>", type="http", auth="public",
                website=False, sitemap=False, methods=["GET"])
    def gz_termos_whatsapp(self, registro_id, **kw):
        """O botão "WhatsApp" de um pedido parado: confere sessão, unidade e pedido, registra o
        clique e redireciona (303) para o wa.me com a mensagem da unidade. O número nunca vai no
        HTML da página."""
        link, recusa = self._gz_link_para_ato()
        if recusa:
            return recusa
        excesso = self._gz_teto_da_hora(link)
        if excesso:
            return excesso
        resultado = link._gz_parados_whatsapp(registro_id)
        if not resultado or not resultado.get("url"):
            self._gz_log()._gz_registrar(link, "negado", na_sessao=True)
            return self._gz_neutro()
        self._gz_log()._gz_registrar(link, "whatsapp", registro=resultado.get("registro"),
                                     empresa=resultado.get("empresa"))
        return self._gz_privado(request.redirect(resultado["url"], code=303, local=False))

    # ── FD1: o lead do CRM e o painel "Notas e histórico" ───────────────
    @http.route("/gz/termos/painel/whatsapp/lead/<int:lead_id>", type="http", auth="public",
                website=False, sitemap=False, methods=["GET"])
    def gz_termos_whatsapp_lead(self, lead_id, **kw):
        """O botão "WhatsApp" de um lead do CRM da aba dos parados: como o do pedido — sessão,
        teto, unidade do link, registro do clique e 303 para o wa.me (o número nunca no HTML)."""
        link, recusa = self._gz_link_para_ato()
        if recusa:
            return recusa
        excesso = self._gz_teto_da_hora(link)
        if excesso:
            return excesso
        resultado = link._gz_parados_whatsapp_lead(lead_id)
        if not resultado or not resultado.get("url"):
            self._gz_log()._gz_registrar(link, "negado", na_sessao=True)
            return self._gz_neutro()
        self._gz_log()._gz_registrar(link, "whatsapp", registro=resultado.get("registro"),
                                     empresa=resultado.get("empresa"),
                                     referencia=resultado.get("referencia"))
        return self._gz_privado(request.redirect(resultado["url"], code=303, local=False))

    # ── FG1: o WhatsApp do termo da aba dos assinados ───────────────────
    @http.route("/gz/termos/painel/whatsapp/termo/<int:contrato_id>", type="http", auth="public",
                website=False, sitemap=False, methods=["GET"])
    def gz_termos_whatsapp_termo(self, contrato_id, **kw):
        """O botão "WhatsApp" de um termo da aba dos assinados: como o dos parados — sessão, teto,
        termo da aba DESTE link, registro do clique (com o termo) e 303 para o wa.me (o número nunca
        no HTML)."""
        link, recusa = self._gz_link_para_ato()
        if recusa:
            return recusa
        excesso = self._gz_teto_da_hora(link)
        if excesso:
            return excesso
        resultado = link._gz_assinados_whatsapp(contrato_id)
        if not resultado or not resultado.get("url"):
            self._gz_log()._gz_registrar(link, "negado", na_sessao=True)
            return self._gz_neutro()
        self._gz_log()._gz_registrar(link, "whatsapp", resultado.get("contrato"),
                                     registro=resultado.get("registro"),
                                     empresa=resultado.get("empresa"),
                                     referencia=resultado.get("referencia"))
        return self._gz_privado(request.redirect(resultado["url"], code=303, local=False))

    def _gz_teto_das_notas(self, link):
        """Abrir o painel das notas: teto PRÓPRIO por hora (`NOTAS_POR_HORA`, anti-raspagem do
        histórico), fora do teto das ações — a recepção abre uma linha atrás da outra."""
        Log = self._gz_log()
        if Log._gz_notas_na_hora(link) < NOTAS_POR_HORA:
            return None
        if Log._gz_limites_na_hora(link) < LIMITES_REGISTRADOS_POR_HORA:
            Log._gz_registrar(link, "limite")
        link._gz_avisar_limite(notas=True)
        return self._gz_neutro(429, "Limite de consultas às notas desta hora atingido. Tente de "
                                    "novo mais tarde ou fale com quem enviou o link.")

    def _gz_notas_resposta(self, link, dados, so_painel, aviso=None, rascunho=""):
        """O painel (fragmento, para o JS) ou a página inteira (sem JS, com "Voltar à lista"). O
        formulário leva a assinatura NOVA da linha (FD2b): o painel só se abre para linha parada."""
        linha = dados.get("linha") or {}
        valores = {
            "link": link,
            "multi": len(link._gz_unidades()) > 1,
            "notas": dados,
            "parado": dados.get("linha") or {},
            "aviso": aviso,
            "rascunho": (rascunho or "")[:2 * NOTA_MAX],
            "nota_max": NOTA_MAX,
            "assinatura": link._gz_assinar_linha(linha["ref"]) if linha.get("ref") else "",
        }
        modelo = "termos_notas_conteudo" if so_painel else "termos_notas_pagina"
        return self._gz_privado(request.render("gz_contratos_clinica.%s" % modelo, valores))

    def _gz_linha_do_termo(self, link, dados):
        """FG1: o painel de um termo da aba dos assinados. A linha é a da LISTA (`_gz_linhas`: nº,
        tipo, titular, dependentes, situação, PDF), com os botões do gancho (`_gz_assinados_acoes`);
        o resto (histórico, notas do CRM, motivo da recusa) vem do gancho das notas."""
        if dados is None:
            return None
        contrato = dados.get("contrato")
        linha = self._gz_linhas(link, contrato)[0] if contrato else {}
        return dict(dados, linha={**linha, **(linha.get("acoes") or {}), "termo": True,
                                  "ref": "t%s" % contrato.id if contrato else ""})

    def _gz_notas_saiu(self, link, ref, so_painel, aviso, rascunho="", assinatura=""):
        """FD2 (D1-M1): a resposta da anotação de um caso que saiu da lista — o aviso e a caixa (para
        corrigir o texto, se não gravou), sem o histórico nem os dados do caso. A caixa leva de volta
        a MESMA assinatura que chegou (FD2b): o caso que saiu não ganha assinatura nova."""
        valores = {"link": link, "ref": ref, "aviso": aviso, "nota_max": NOTA_MAX,
                   "rascunho": (rascunho or "")[:2 * NOTA_MAX], "so_painel": so_painel,
                   "assinatura": assinatura}
        return self._gz_privado(request.render("gz_contratos_clinica.termos_notas_saiu", valores))

    @http.route("/gz/termos/painel/notas/<string:ref>", type="http", auth="public",
                website=False, sitemap=False, methods=["GET", "POST"])
    def gz_termos_notas(self, ref, fragmento=None, texto=None, **kw):
        """O painel "Notas e histórico" de uma linha da aba dos parados.

        GET: o painel (`?fragmento=1`, só ele, para o JS; sem, a página inteira) e o registro
        `viu_notas`, no teto próprio das notas. POST (CSRF, pelo formulário do painel): grava a
        anotação pelo gancho (nota interna, sem e-mail) e devolve o painel atualizado, no teto das
        ações (`anotou`); se NÃO gravou (texto vazio, invisível ou longo), o painel devolvido é uma
        leitura: teto das notas e `viu_notas` (FD2, D1-1). Gravar vale também para o caso das
        unidades do link que andou e saiu da lista (FD2, D1-M1: o aviso e a caixa, sem histórico).
        FD2b: todo POST exige a assinatura da linha (`assinatura`, campo oculto do formulário do
        painel: HMAC do servidor sobre link, endereço atual, ref e carimbo, 24 h) — sem ela, ou de
        outro link, de outra ref, de outro endereço ou vencida, a resposta é a mesma da ref que não
        existe. Referência fora do formato, de outra unidade (ou, para ler, que deixou de ser
        parada): a página neutra (404) e o "Recusado" da sessão — a recusa conta no teto das ações
        (P2).

        FG1: a referência `t<id>` é um termo da aba dos ASSINADOS — o mesmo painel e as mesmas
        regras (tetos, registro com o termo, assinatura da linha no POST), pelos ganchos
        `_gz_assinados_notas`/`_gz_assinados_anotar`; ler e gravar, só o termo que a aba mostraria
        àquele link."""
        link, recusa = self._gz_link_para_ato()
        if recusa:
            return recusa
        Log = self._gz_log()
        so_painel = fragmento == "1"
        valida = isinstance(ref, str) and bool(REF_LINHA.fullmatch(ref))
        termo = valida and ref[0] == "t"
        if termo:
            def ler(referencia):
                return self._gz_linha_do_termo(link, link._gz_assinados_notas(referencia))
            gravar = link._gz_assinados_anotar
        else:
            ler, gravar = link._gz_parados_notas, link._gz_parados_anotar
        if request.httprequest.method == "POST":
            excesso = self._gz_teto_da_hora(link)
            if excesso:
                return excesso
            assinatura = kw.get("assinatura")
            assinada = valida and link._gz_assinatura_valida(ref, assinatura)
            resultado = gravar(ref, texto if isinstance(texto, str) else "") if assinada else None
            if resultado is None:
                Log._gz_registrar(link, "negado", na_sessao=True)
                return self._gz_neutro()
            if resultado.get("ok"):
                Log._gz_registrar(link, "anotou", resultado.get("contrato"),
                                  registro=resultado.get("registro"),
                                  empresa=resultado.get("empresa"),
                                  referencia=resultado.get("referencia"))
            aviso = {"tipo": "ok" if resultado.get("ok") else "erro",
                     "texto": resultado.get("mensagem") or ""}
            rascunho = "" if resultado.get("ok") else texto
            if resultado.get("saiu"):
                # FD2 (D1-M1): o caso andou e saiu da lista com o painel aberto — a anotação ainda
                # vale (o gancho gravou ou disse o que falta), mas o histórico dele não volta.
                return self._gz_notas_saiu(link, ref, so_painel, aviso, rascunho, assinatura)
            if not resultado.get("ok"):
                # FD2 (D1-1): o POST que NÃO grava devolve o histórico — é uma leitura como o GET: o
                # teto próprio das notas e o registro `viu_notas` (sem isto, um link vazado lia o
                # histórico de todas as linhas sem limite e sem rastro).
                excesso = self._gz_teto_das_notas(link)
                if excesso:
                    return excesso
            dados = ler(ref)
            if dados is None:
                return self._gz_notas_saiu(link, ref, so_painel, aviso, rascunho, assinatura)
            if not resultado.get("ok"):
                Log._gz_registrar(link, "viu_notas", dados.get("contrato"),
                                  registro=dados.get("registro"),
                                  empresa=dados.get("empresa"),
                                  referencia=dados.get("referencia"))
            return self._gz_notas_resposta(link, dados, so_painel, aviso=aviso, rascunho=rascunho)
        excesso = self._gz_teto_das_notas(link)
        if excesso:
            return excesso
        dados = ler(ref) if valida else None
        if dados is None:
            excesso = self._gz_teto_da_hora(link)
            if excesso:
                return excesso
            Log._gz_registrar(link, "negado", na_sessao=True)
            return self._gz_neutro()
        Log._gz_registrar(link, "viu_notas", dados.get("contrato"), registro=dados.get("registro"),
                          empresa=dados.get("empresa"), referencia=dados.get("referencia"))
        return self._gz_notas_resposta(link, dados, so_painel)

    # ── download ────────────────────────────────────────────────────────
    @http.route("/gz/termos/painel/pdf/<int:contrato_id>", type="http", auth="public",
                website=False, sitemap=False, methods=["GET"])
    def gz_termos_pdf(self, contrato_id, **kw):
        link = self._gz_link_da_sessao()
        if not link:
            return self._gz_neutro()
        Log = self._gz_log()
        # Das unidades do link, qualquer que seja a escolhida no seletor (o link dá as todas).
        contrato = request.env["gz.contrato"].sudo().with_context(active_test=False).search(
            link._gz_dominio_termos() + [("id", "=", contrato_id)], limit=1)
        pedido = contrato.request_id
        # FR9: o termo assinado em papel baixa o papel anexado (foto ou PDF).
        final = contrato._gz_documento_final() if contrato else {}
        valido = bool(final) and (final["meio"] == "papel" or pedido.state == "assinado")
        # O teto ANTES da recusa (PAR2, P2): id fora do link também conta, e depois do teto nem
        # a recusa é gravada.
        excesso = self._gz_teto_da_hora(
            link, contrato if valido else None,
            "Limite de downloads desta hora atingido. Tente de novo mais tarde ou fale com quem "
            "enviou o link.")
        if excesso:
            return excesso
        if not valido:
            # Trocar o id na URL nunca alcança termo de unidade fora do link: resposta igual à de
            # termo inexistente.
            Log._gz_registrar(link, "negado", na_sessao=True)
            return self._gz_neutro()
        conteudo = base64.b64decode(final["conteudo"])
        if final["meio"] != "papel":
            pedido._gz_log("baixado", ip=request.httprequest.remote_addr or "",
                           notas="Página da recepção — link %s" % link.name)
        else:
            contrato.message_post(body="Termo em papel baixado pela página da recepção — link %s"
                                  % link.name, subtype_xmlid="mail.mt_note")
        Log._gz_registrar(link, "baixou", contrato)
        return self._gz_privado(request.make_response(conteudo, headers=[
            ("Content-Type", final["mimetype"]),
            ("Content-Length", str(len(conteudo))),
            ("Content-Disposition", content_disposition(
                final["nome"] or "%s.pdf" % contrato.name, "attachment")),
        ]))
