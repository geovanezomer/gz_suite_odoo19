# -*- coding: utf-8 -*-
"""A Gestão de Contratos em /recepcao/contratos (R1: as leituras; os atos do R2 em `acoes.py`).

**Toda rota daqui passa pela porta** (`porta`, abaixo; a varredura `test_r1_porta` reprova rota sem
ela): `auth="user"`, a porta lê o Ator do banco (usuário da área + unidades + unidade escolhida),
recusa com o MESMO 404 neutro (exista o pedido ou não, seja de outra unidade ou de ninguém), e só
então a rota lê, em `sudo`, pelo pedido e com o domínio da unidade (`gz.recepcao.porta`). O que vai
para o template é a lista fixa de chaves de `gz.recepcao.consulta`.

* `website=False` e layout próprio (`gz_portal_recepcao.layout`): sem `website.layout` — nada de
  Pixel, GTM nem Clarity (o `gz_tracking` herda o layout do site) numa página com foto de documento.
* Cabeçalhos privados em toda resposta da área (200, 303, 404, 429): `no-store`, `noindex`,
  `no-referrer`, sem moldura, `nosniff`; a página com CSP só do próprio site.
* BUSCAR por POST (o CPF não vai para o endereço nem para o log); o texto não é gravado.
* Fotos SÓ pela rota da área (`/recepcao/contratos/pedido/<id>/foto/<campo>`, lista branca de
  campos), cada abertura registrada (quem, quando, qual), `no-store`, sem `ETag`; nunca
  `/web/content` (o portal não lê anexo — e não haveria registro). Tetos por hora: fotos 120,
  buscas 60, pedidos e históricos 300 → 429.
* Ids na URL como texto, conferidos aqui (`[0-9]{1,9}`): número enorme ou com dígito Unicode vira a
  página neutra, nunca 500.
* Toda rota grava no banco antes de responder (o padrão `gravar_antes_da_sessao` da FN7): a porta
  mexe na sessão em toda requisição.
"""
import base64
import functools
import re
import secrets
from datetime import datetime
from urllib.parse import quote, urlencode

import pytz

from odoo import fields, http
from odoo.http import request
from odoo.modules.module import get_manifest
from odoo.tools.mimetypes import guess_mimetype

from odoo.addons.gz_clinica_adesao.models.captura_balcao import ESTADOS_CAPTURA

from ..models.ator import Ator
from ..models.consultas import ABAS, FILTROS_CONFERIR, FILTROS_ESPERANDO, FOTOS_DA_AREA, \
    ROTULO_FOTO
from ..models.fr12 import ACEITA, SUBSTITUIVEIS
from ..models.ir_http import minutos_de_inatividade
from .login import AREA

#: a versão que vai no "?v=" do CSS/JS da área: a do MANIFESTO (2610o — era um texto fixo desde a
#: 6.3.0 e o navegador ficava até 7 dias com o JS antigo, o cache dos arquivos estáticos do Odoo)
VERSAO = get_manifest("gz_portal_recepcao").get("version") or "0"
CHAVE = "gz_rc"
ID = re.compile(r"[0-9]{1,9}")
CABECALHOS_PRIVADOS = (
    ("Cache-Control", "no-store, max-age=0"),
    ("Pragma", "no-cache"),
    ("X-Robots-Tag", "noindex, nofollow, noarchive"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("X-Content-Type-Options", "nosniff"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
)
#: a página: só recursos do próprio site (CSS, JS e fontes do módulo; o visualizador de PDF do Odoo)
CSP_PAGINA = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; "
              "script-src 'self'; font-src 'self'; frame-src 'self'; connect-src 'self'; "
              "form-action 'self' https://wa.me https://api.whatsapp.com; base-uri 'none'; object-src 'none'; frame-ancestors 'none'")
CSP_ARQUIVO = "default-src 'none'; frame-ancestors 'none'; sandbox"
TIPOS_DE_FOTO = ("image/jpeg", "image/png", "image/webp", "application/pdf")
#: tetos por hora (parecer 07 §7.8; valores de partida para o dono calibrar)
TETOS = {"viu_foto": 120, "buscou": 60, "abriu_pedido": 300, "viu_notas": 300,
         # R2
         "viu_telefone": 60, "whatsapp": 60, "baixou_contrato": 60, "viu_relatorio": 120,
         "exportou_relatorio": 30,
         # FR6: o pacote para o convênio (relatório + até 200 termos assinados)
         "exportou_pacote": 10,
         # FR9: o termo impresso para a assinatura em papel
         "imprimiu_termo_papel": 60,
         # FR8
         "viu_auditoria": 120,
         # FR11: a impressão da lista da Auditoria (o mesmo teto do PDF do relatório)
         "imprimiu_auditoria": 30,
         # FR14: o termo de exclusão ou cancelamento impresso
         "saida_imprimiu": 60,
         # obra 0811 (R-SEG, item 1): o Aprovar (as aprovações feitas na hora)
         "aprovou": 300,
         # REL: a resposta "Sim" à pergunta "Já enviou?" e a busca do CEP no servidor
         "confirmou_envio": 30, "buscou_cep": 120,
         # obra 0811 (R-SEG parte 2): "Atualizar contato" — V4 (ENG-02): o teto dos envios de
         # código saiu (só a validade de 10 min e as 5 tentativas do código, no núcleo); fica o
         # da gaveta e da situação (o celular e o e-mail completos do titular: revisão p2, I1)
         "abriu_contato": 120}
LIMITES_REGISTRADOS_POR_HORA = 10
#: FR6: o detalhe do "Abriu o pedido" — a ficha mostra o CPF e o celular inteiros (dono, 24/10)
CAMPO_CPF_INTEIRO = "CPF e celular completos"
NEGADOS_REGISTRADOS_POR_HORA = 30
PDFJS = "/web/static/lib/pdfjs/web/viewer.html?file=%s#pagemode=none"
#: os avisos depois de um ato (a página só recebe o CÓDIGO; o texto é este, fixo)
AVISOS = {
    "aprovado": "Aprovado! O associado recebe a mensagem no WhatsApp e já pode agendar.",
    "foto_pedida": "Pedido de nova foto enviado para o WhatsApp do associado (pela fila). O pedido "
                   "foi para \"Esperando o associado\".",
    "nao_aprovado": "Pedido não aprovado. A mensagem com o motivo foi para a fila do WhatsApp.",
    "bloqueado": "Pedido bloqueado. O gestor foi avisado. Nenhuma mensagem foi ao número do "
                 "pedido.",
    "reenviado": "Link reenviado para o WhatsApp do associado (pela fila).",
    "codigo_liberado": "Código liberado: o associado já pode pedir um código novo na página.",
    # 2611a: o que barrava o Aprovar, resolvido na ficha
    "tirado": "Pronto: a pessoa saiu do pedido. Ao aprovar, a família é avisada de que ela ficou "
              "de fora.",
    "cadastro_ligado": "Cadastro existente ligado à família. Se o titular já tinha assinado, o "
                       "termo de quem entrou foi para ele assinar; assinado, o pedido volta para "
                       "aprovar.",
    "troca_confirmada": "Troca de celular confirmada. O termo foi para o celular novo; assinado, o "
                        "pedido volta para aprovar.",
    # 2611a (decisão 5 do dono): o termo em papel não recebe mensagem
    "aprovado_papel": "Aprovado! Este associado assinou em papel e não recebe mensagem: LIGUE para "
                      "ele e avise que já pode agendar.",
    "capturado": "Foto capturada no balcão e guardada no pedido.",
    # FR12
    "foto_substituida": "Foto atualizada no pedido. A anterior ficou no histórico. Confira de novo "
                        "os itens desta foto.",
    "ligacao": "Ligação registrada.",
    "nota": "Nota salva no histórico do pedido.",
    "repetido": "Isto já tinha sido feito (o clique chegou duas vezes). Nada foi repetido.",
    "saiu": "Este pedido não está mais nesta lista: outra pessoa já resolveu, ou ele andou.",
    "contrato": "Contrato enviado.",
    # R3 (FR3)
    "corrigido": "Termo novo enviado para o WhatsApp do associado. Quando ele assinar, o anterior "
                 "fica como \"Substituído\"; até lá, o termo assinado continua valendo.",
    "devolvido": "Link de correção enviado ao associado. O termo atual continua valendo.",
    "editado": "Contrato enviado para o titular assinar no celular. O contrato atual vale até lá.",
    # FR15: o Editar em papel
    "editado_papel": "Salvo para assinar em papel. Imprima, o titular assina cada termo e anexe "
                     "os papéis assinados. O contrato atual vale até lá.",
    # R4c: o lembrete manual da cooperativa
    "cooperativa": "Anotado: a cooperativa foi avisada. O lembrete saiu da lista.",
    # FR9: a assinatura em papel
    "papel_anexado": "Termo assinado em papel anexado. Se faltava só ele, o pedido foi para "
                     "\"Para conferir\"; se há outro termo, anexe o próximo.",
    # FR8
    "fila_zerada": "Fila zerada: nada mais para conferir.",
    # FR13 (V15, dono 10/11 13:03: a pergunta de segunda-feira de volta)
    "envio_respondido": "Resposta registrada. Obrigado!",
    "ligacao_amanha": "Ligação registrada. Ele volta para \"Ligar\" amanhã.",
    "ligacao_fechou": "Ligação registrada: contrato fechado. Ele sai de \"Ligar\" por hoje.",
    "ligacao_fechou_link": "Ligação registrada e link reenviado (pela fila do WhatsApp).",
    "declinou": "Ligação registrada. O pedido foi encerrado com o motivo.",
    "retencao_manteve": "Ótimo: o contrato continua. Nada foi registrado como cancelamento.",
    "retencao_amanha": "Ligação registrada. Tente de novo amanhã; o pedido de cancelamento ainda "
                       "não foi registrado.",
    # FR14: exclusão ou cancelamento
    "saida_salvo": "Termo salvo. Imprima, peça a assinatura do titular e anexe o papel assinado.",
    "saida_enviado": "Termo enviado ao titular para assinar no celular. A saída acontece quando "
                     "ele assinar.",
    "saida_concluida": "Papel assinado anexado: a saída foi feita. Agora a recepção avisa a "
                       "cooperativa e responde \"Já enviou?\" no lembrete.",
    "saida_descartado": "Termo descartado. Nada mudou no contrato.",
    "saida_cooperativa": "Anotado: a cooperativa foi avisada.",
    # correção 1 da obra 0512 (REV-1)
    "divergencia_resolvida": "Anotado: a divergência da cooperativa foi resolvida.",
    # REL (item 2, PRD §5-I): a resposta à pergunta "Já enviou?" (V4: a pergunta única)
    "envio_confirmado": "Registrado: o relatório foi marcado como enviado.",
    "envio_sem_arquivo": "Esta pergunta já foi respondida ou não é mais sua. Nada foi marcado.",
    "envio_depois": "Certo. Quando enviar, responda \"Sim\" à pergunta \"Já enviou?\" aqui.",
    "envio_desfeito": "Desfeito: o relatório voltou a \"não enviado\" e a pergunta volta a aparecer.",
    # obra 0811 (R-SEG parte 2; PRD §5-B10, §5-H1)
    "contato_atualizado": "Contato atualizado. As próximas mensagens vão para o contato novo.",
    "numero_errado": "Registrado: número errado. Nada mais vai para este número neste pedido. Para "
                     "seguir, atualize o contato.",
    "numero_errado_desfeito": "Desfeito: o número deixou de estar marcado como errado.",
}
#: obra 0811 (UI-05): o TOM de cada aviso para o toast — "ok" | "info" | "atencao" (sem chave:
#: "ok"). A casca (L1b) lê AVISOS e AVISOS_TOM; quem acrescenta um aviso põe o tom aqui também.
AVISOS_TOM = {
    "repetido": "info", "saiu": "info", "saida_descartado": "info", "retencao_amanha": "info",
    "bloqueado": "atencao", "nao_aprovado": "atencao", "declinou": "atencao",
    # REL
    "envio_sem_arquivo": "info", "envio_depois": "info",
    "envio_desfeito": "info",
    # obra 0811 (R-SEG parte 2)
    "numero_errado": "atencao", "numero_errado_desfeito": "info",
}
#: as abas da tela (a de relatório não é lista de pedidos: rota própria). FR5: a aba
#: "resolvidos" (chave técnica, na URL) aparece como "Concluídos".
ROTULOS_ABAS = {"conferir": "Para conferir", "esperando": "Esperando o associado",
                "ligar": "Ligar", "resolvidos": "Concluídos", "auditoria": "Auditoria",
                # REL (ENG-REL §4, D-V6): a aba leva aos três relatórios (inclusão, exclusão e
                # cancelamento)
                "relatorio": "Relatórios de contratos"}


def novo_ato():
    """O código de ato de um formulário que grava (contra o duplo clique: `gz.recepcao.ato`)."""
    return secrets.token_urlsafe(18)


def _numero(texto):
    """O id da URL: só dígitos ASCII, até 9 (senão None)."""
    if isinstance(texto, str) and ID.fullmatch(texto):
        return int(texto)
    return None


def porta(precisa_unidade=True):
    """A porta única de toda rota da área. Recusa → o MESMO 404 neutro. `precisa_unidade`: sem
    unidade escolhida (mais de uma permitida), vai para a escolha."""
    def decorador(rota):
        @functools.wraps(rota)
        def com_porta(self, *args, **kw):
            kw.pop("ator", None)
            ator = self._gz_ator()
            if ator is None:
                resposta = self._gz_neutro()
            elif not ator.unidades:
                resposta = self._gz_privado(request.render(
                    "gz_portal_recepcao.sem_unidade", self._gz_valores(ator)))
            elif precisa_unidade and not ator.unidade:
                resposta = self._gz_privado(request.redirect(AREA + "/unidade", code=303))
            else:
                request.env["ir.http"]._gz_rc_tocar()
                resposta = self._gz_privado(rota(self, ator, *args, **kw))
            # FN7: tudo para o banco ANTES de a sessão ir para o disco (a porta mexe na sessão).
            request.env.cr.flush()
            return resposta
        com_porta.gz_porta = True
        return com_porta
    return decorador


class GzRecepcaoArea(http.Controller):

    # ── utilidades ─────────────────────────────────────────────────────
    @staticmethod
    def _gz_privado(resposta, csp=CSP_PAGINA):
        """Os cabeçalhos privados. A rota que já pôs a SUA política (a câmera na captura, o CEP no
        Contrato de Dependentes) fica com ela: a porta não a troca."""
        for nome, valor in CABECALHOS_PRIVADOS:
            if nome == "Permissions-Policy" and resposta.headers.get("X-Gz-Politica"):
                continue
            resposta.headers[nome] = valor
        if csp and not resposta.headers.get("X-Gz-Politica"):
            resposta.headers["Content-Security-Policy"] = csp
        return resposta

    @staticmethod
    def _gz_log():
        return request.env["gz.recepcao.log"]

    def _gz_neutro(self, status=404, motivo=None, registrar=True):
        """A MESMA página para qualquer "não" (não revela se o pedido existe, de quem é nem de que
        unidade). A recusa vai para o registro (até 30 por hora por usuário)."""
        if registrar and request.env.uid and not request.env.cr.readonly:
            Log = self._gz_log()
            if Log._gz_contar("negado") < NEGADOS_REGISTRADOS_POR_HORA:
                Log._gz_registrar("negado")
        return self._gz_privado(request.render(
            "gz_portal_recepcao.neutro",
            {"motivo": motivo or "Página não encontrada.", "versao": VERSAO}, status=status))

    def _gz_teto(self, ator, ato, como_json=False, texto=None):
        """None, ou a resposta 429 quando o usuário passou do teto da hora para `ato`. Obra 0811:
        `texto` troca a frase; `como_json` responde {"ok": False, "erro": texto} (rota JSON)."""
        Log = self._gz_log()
        if Log._gz_contar(ato) < TETOS[ato]:
            return None
        if Log._gz_contar("limite") < LIMITES_REGISTRADOS_POR_HORA:
            Log._gz_registrar("limite", empresa=ator.unidade)
        texto = texto or ("Muitas consultas nesta hora. Espere um pouco e tente de novo; se "
                          "precisar, fale com o gestor.")
        if como_json:
            return self._gz_privado(request.make_json_response(
                {"ok": False, "erro": texto}, status=429))
        return self._gz_neutro(429, texto, registrar=False)

    def _gz_ator(self):
        """O Ator desta requisição (lido do banco), com a unidade da sessão revalidada."""
        dados = request.session.get(CHAVE)
        guardada = dados.get("u") if isinstance(dados, dict) else None
        ator = request.env["gz.recepcao.porta"]._gz_ator(
            guardada if isinstance(guardada, int) else None)
        if ator is None:
            return None
        if ator.unidade and ator.unidade.id != guardada:
            # Só uma unidade possível (ou a guardada saiu e sobrou uma): entra nela agora.
            self._gz_entrar(ator)
        elif not ator.unidade and guardada is not None:
            request.session.pop(CHAVE, None)
            request.gz_rc_mexeu_unidade = True     # 2611b: esta requisição decide a unidade
        return ator

    def _gz_entrar(self, ator):
        """Entrar na unidade: o "NOVO" conta a partir do último acesso dela à unidade; registro."""
        Log = self._gz_log()
        ultimo = Log._gz_ultimo_acesso(ator.unidade)
        request.session[CHAVE] = {"u": ator.unidade.id,
                                  "novo": fields.Datetime.to_string(ultimo) if ultimo else ""}
        # 2611b: esta requisição escolheu a unidade — ela grava a dela (`ir_http`, item 7)
        request.gz_rc_mexeu_unidade = True
        Log._gz_registrar("unidade", empresa=ator.unidade)

    @staticmethod
    def _gz_novo_desde():
        dados = request.session.get(CHAVE)
        texto = dados.get("novo") if isinstance(dados, dict) else ""
        if not isinstance(texto, str) or not texto:
            return None
        try:
            return fields.Datetime.to_datetime(texto)
        except ValueError:
            return None

    @staticmethod
    def _gz_ambiente(ator):
        return request.env["gz.recepcao.porta"]._gz_ambiente(ator.unidade)

    def _gz_valores(self, ator, **extra):
        """O que o layout precisa: quem, a unidade, o contador da sessão, o token do formulário."""
        unidade = ator.unidade
        valores = {
            "versao": VERSAO,
            "csrf": request.csrf_token(),
            "quem": ator.usuario.sudo().name or "",
            "unidade_nome": unidade._gz_adesao_nome_unidade() if unidade else "",
            "multi": len(ator.unidades) > 1,
            "sessao_segundos": minutos_de_inatividade(request.env) * 60,
            "sessao_minutos": minutos_de_inatividade(request.env),
            "titulo": "Gestão de Contratos",
            "novo_ato": novo_ato,
            "aviso": self._gz_aviso(ator) if request.httprequest.method == "GET" else "",
            # FR15: o rascunho do navegador volta só na página aberta de novo (GET); na volta de um
            # erro (POST) valem os dados que o servidor devolveu
            "rascunho_novo": request.httprequest.method == "GET",
            "uid_area": ator.usuario.id,
        }
        valores.update(extra)
        return valores

    @staticmethod
    def _gz_aviso(ator):
        """O aviso do topo (só o CÓDIGO vem na URL). FR8: depois de "Aprovar e abrir o próximo", o
        número do pedido aprovado (`ap`, conferido aqui: aprovado e da unidade da sessão)."""
        codigo = request.params.get("aviso")
        texto = AVISOS.get(codigo) or ""
        if codigo in ("aprovado", "aprovado_papel") and ator.unidade:
            feito = request.env["gz.recepcao.porta"]._gz_pedido_historico(
                ator, _numero(request.params.get("ap")))
            if feito and feito.estado == "concluida" and codigo == "aprovado_papel":
                telefone = feito.sudo().titular_id.phone or ""
                texto = "%s aprovado \u2713 %s%s" % (
                    feito.name, AVISOS["aprovado_papel"].split("! ", 1)[1],
                    (" Telefone do cadastro: %s." % telefone) if telefone else "")
                if request.params.get("zerada") == "1":
                    texto += " " + AVISOS["fila_zerada"]
            elif feito and feito.estado == "concluida":
                texto = "%s aprovado \u2713" % feito.name
                if request.params.get("zerada") == "1":
                    texto += " " + AVISOS["fila_zerada"]
        return texto

    def _gz_abas(self, ator, ativa):
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        contadores = Consulta._gz_contadores(ator.unidade)
        abas = [{"chave": chave, "rotulo": ROTULOS_ABAS[chave], "qtd": contadores[chave],
                 "url": "%s?%s" % (AREA, urlencode({"aba": chave})), "ativa": chave == ativa}
                for chave in ABAS]
        # FR8: o resumo do "A enviar" (o Meu dia usa); FR11: a aba Auditoria é a ÚLTIMA, sem número
        coop = Consulta._gz_coop_resumo(ator.unidade)
        contadores["coop"] = coop
        abas.append({"chave": "relatorio", "rotulo": ROTULOS_ABAS["relatorio"], "qtd": "",
                     "url": AREA + "/relatorio", "ativa": ativa == "relatorio"})
        abas.append({"chave": "auditoria", "rotulo": ROTULOS_ABAS["auditoria"], "qtd": "",
                     "url": AREA + "/auditoria", "ativa": ativa == "auditoria"})
        return abas, contadores

    def _gz_marca_dagua(self, ator):
        agora = datetime.now(pytz.timezone(ator.unidade.partner_id.tz or "America/Sao_Paulo"))
        primeiro = (ator.usuario.sudo().name or "").split()
        return "%s · %s · %s" % (primeiro[0] if primeiro else "", ator.unidade._gz_adesao_nome_unidade(),
                                 agora.strftime("%d/%m %H:%M"))

    # ── entrar e escolher a unidade ─────────────────────────────────────
    @http.route(AREA + "/unidade", type="http", auth="user", website=False, sitemap=False,
                methods=["GET", "POST"])
    @porta(precisa_unidade=False)
    def gz_rc_unidade(self, ator, unidade=None, **kw):
        if request.httprequest.method == "POST":
            numero = _numero(unidade)
            escolhida = ator.unidades.filtered(lambda empresa: empresa.id == numero)
            if not escolhida:
                return self._gz_neutro()
            self._gz_entrar(Ator(ator.usuario, ator.unidades, escolhida))
            # Trocar de unidade troca a sessão (parecer 07 §7.2).
            request.session.should_rotate = True
            return request.redirect(AREA, code=303)
        if len(ator.unidades) == 1:
            return request.redirect(AREA, code=303)
        unidades = []
        for empresa in ator.unidades:
            Consulta = request.env["gz.recepcao.porta"]._gz_ambiente(empresa)["gz.recepcao.consulta"]
            quantos = Consulta._gz_contadores(empresa)["conferir"]
            unidades.append({
                "id": empresa.id, "nome": empresa._gz_adesao_nome_unidade(),
                "info": "%s para conferir" % quantos if quantos else "Nada para conferir agora",
                "atual": empresa == ator.unidade,
            })
        return request.render("gz_portal_recepcao.unidade", self._gz_valores(
            ator, unidades=unidades, primeiro=(ator.usuario.sudo().name or "").split()[:1]))

    # ── as abas e a busca ───────────────────────────────────────────────
    @http.route(AREA, type="http", auth="user", website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_lista(self, ator, aba=None, filtro=None, p=None, **kw):
        return self._gz_lista(ator, aba, filtro, p)

    @http.route(AREA + "/buscar", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta()
    def gz_rc_buscar(self, ator, q=None, aba=None, filtro=None, **kw):
        excesso = self._gz_teto(ator, "buscou")
        if excesso:
            return excesso
        env = self._gz_ambiente(ator)
        busca = env["gz.recepcao.consulta"]._gz_buscar(ator.unidade, q if isinstance(q, str) else "")
        if busca["tipo"] != "curto":
            self._gz_log()._gz_registrar("buscou", empresa=ator.unidade)
        busca["texto"] = (q or "").strip()[:100] if busca["tipo"] == "nome" else ""
        # Q9 (obra 2811): CPF ou UC de UMA família só vai direto à ficha dela (um clique a menos)
        ficha = env["gz.recepcao.consulta"]._gz_busca_uma_familia(busca)
        if ficha:
            return request.redirect(ficha, code=303)
        return self._gz_lista(ator, aba, filtro, 1, busca=busca)

    def _gz_lista(self, ator, aba, filtro, p, busca=None):
        aba = aba if aba in ABAS else "conferir"
        env = self._gz_ambiente(ator)
        Consulta = env["gz.recepcao.consulta"]
        dados = Consulta._gz_lista(ator.unidade, aba, filtro or "todos", p,
                                   novo_desde=self._gz_novo_desde())
        abas, contadores = self._gz_abas(ator, aba)
        filtros = [{"chave": chave, "rotulo": rotulo, "ativo": chave == dados["filtro"],
                    "url": "%s?%s" % (AREA, urlencode({"aba": aba, "filtro": chave}))}
                   for chave, rotulo in (FILTROS_CONFERIR if aba == "conferir"
                                         else FILTROS_ESPERANDO)]

        def endereco(pagina):
            parametros = {"aba": aba, "p": pagina}
            if aba in ("esperando", "conferir") and dados["filtro"] != "todos":
                parametros["filtro"] = dados["filtro"]
            return "%s?%s" % (AREA, urlencode(parametros))

        prazo = env["gz.clinica.adesao"].new({"company_id": ator.unidade.id})._gz_prazo_tamanho()
        return request.render("gz_portal_recepcao.lista", self._gz_valores(
            ator, aba=aba, abas=abas, filtros=filtros, filtro=dados["filtro"],
            linhas=dados["linhas"], total=dados["total"], pagina=dados["pagina"],
            url_anterior=endereco(dados["pagina"] - 1) if dados["anterior"] else "",
            url_proxima=endereco(dados["pagina"] + 1) if dados["tem_mais"] else "",
            dica=ator.unidade._gz_rc_dica(aba), prazo=prazo, busca=busca,
            lembretes=Consulta._gz_lembretes_cooperativa(ator.unidade),
            saidas=env["gz.recepcao.saida"]._gz_resumo(ator.unidade),
            meu_dia=Consulta._gz_meu_dia_texto(ator.unidade, contadores, contadores["coop"]),
            titulo="(%s) Gestão de Contratos" % contadores["conferir"]
            if contadores["conferir"] else "Gestão de Contratos"))

    # ── o pedido (conferência só leitura) ───────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_pedido(self, ator, ref, **kw):
        pedido = request.env["gz.recepcao.porta"]._gz_pedido(ator, _numero(ref))
        if not pedido:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "abriu_pedido")
        if excesso:
            return excesso
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        ficha = Consulta._gz_ficha(pedido)
        for foto in ficha["fotos"]:
            foto["visor"] = PDFJS % quote(foto["url"], safe="") if foto["pdf"] else foto["url"]
        valores = self._gz_valores_pedido(ator, pedido, ficha)
        # FR6: a ficha mostra o CPF e o celular inteiros — a abertura diz isso no registro
        self._gz_log()._gz_registrar("abriu_pedido", empresa=ator.unidade, pedido=pedido,
                                     campo=CAMPO_CPF_INTEIRO)
        return request.render("gz_portal_recepcao.pedido", self._gz_valores(ator, **valores))

    def _gz_valores_pedido(self, ator, pedido, ficha, erro="", respostas=None):
        """O que a conferência (e a volta dela com um erro) mostra."""
        env = self._gz_ambiente(ator)
        Consulta = env["gz.recepcao.consulta"]
        conferir = bool(pedido.filtered_domain(Consulta._gz_dominio_aba(ator.unidade, "conferir")))
        Acao = env["gz.recepcao.acao"]
        # V3 (dono, 09/11 18:18): a UC digitada aparece INTEIRA na ficha (também no cadastro em
        # "Para conferir"); quem confere compara com a conta de luz (desfeito o O1 da 0811a)
        if conferir and not erro:
            # obra 0811: o que já para o Aprovar (O8) aparece ao abrir a ficha
            erro = Acao._gz_aprovar_barrado(pedido)
        substituir = [{"campo": campo, "rotulo": rotulo, "aceita": ACEITA[campo]}
                      for campo, rotulo in SUBSTITUIVEIS
                      if campo != "foto_documento_verso" or pedido.sudo().tipo_documento == "rg"] \
            if pedido.tipo == "cadastro" and pedido.estado in ESTADOS_CAPTURA else []
        return dict(
            ficha=ficha, notas=Consulta._gz_quantas_notas(pedido),
            historico_url="%s/pedido/%d/historico" % (AREA, pedido.id),
            dica=ator.unidade._gz_rc_dica("conferencia"), marca_dagua=self._gz_marca_dagua(ator),
            titulo="%s · Gestão de Contratos" % ficha["numero"],
            conferir=conferir, versao=Acao._gz_versao(pedido) if conferir else "",
            erro=erro, respostas=respostas or {},
            esperando=bool(pedido.filtered_domain(
                Consulta._gz_dominio_aba(ator.unidade, "esperando"))),
            reenviar=bool(Acao._gz_tipo_reenvio(pedido)),
            # FR8: o pedido do "Esperando" que passou do prazo (o bloco vai para o topo)
            atrasado=Consulta._gz_atrasado_dias(ator.unidade, pedido),
            # FR12: os "Upload da …" abaixo das fotos e o "Capturar no balcão" junto, secundário
            # (cadastro novo antes da aprovação: a mesma regra da gravação, `ESTADOS_CAPTURA`)
            substituir=substituir, capturar=bool(substituir))

    @http.route(AREA + "/pedido/<string:ref>/foto/<string:campo>", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_foto(self, ator, ref, campo, **kw):
        if campo not in FOTOS_DA_AREA:
            return self._gz_neutro()
        pedido = request.env["gz.recepcao.porta"]._gz_pedido(ator, _numero(ref))
        dado = pedido[campo] if pedido else False
        if not dado:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "viu_foto")
        if excesso:
            return excesso
        bruto = base64.b64decode(dado)
        tipo = guess_mimetype(bruto)
        if tipo not in TIPOS_DE_FOTO:
            return self._gz_neutro()
        self._gz_log()._gz_registrar("viu_foto", empresa=ator.unidade, pedido=pedido,
                                     campo=ROTULO_FOTO[campo])
        resposta = request.make_response(bruto, headers=[
            ("Content-Type", tipo), ("Content-Length", str(len(bruto))),
            ("Content-Disposition", "inline"),
        ])
        return self._gz_privado(resposta, csp=CSP_ARQUIVO)

    @http.route(AREA + "/pedido/<string:ref>/historico", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_historico(self, ator, ref, fragmento=None, **kw):
        Porta = request.env["gz.recepcao.porta"]
        pedido = Porta._gz_pedido_historico(ator, _numero(ref))
        if not pedido:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "viu_notas")
        if excesso:
            return excesso
        dados = self._gz_ambiente(ator)["gz.recepcao.consulta"]._gz_historico(pedido, ator.unidade)
        self._gz_log()._gz_registrar("viu_notas", empresa=ator.unidade, pedido=pedido)
        modelo = "gaveta_conteudo" if fragmento == "1" else "gaveta_pagina"
        return request.render("gz_portal_recepcao.%s" % modelo, self._gz_valores(
            ator, historico=dados, pedido_id=pedido.id, nota_texto="", erro_nota="",
            nota_salva=False))

    # ── a sessão ───────────────────────────────────────────────────────
    @http.route(AREA + "/continuar", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta(precisa_unidade=False)
    def gz_rc_continuar(self, ator, **kw):
        """"Continuar" do aviso de fim de sessão: a porta já marcou o uso."""
        return request.make_json_response(
            {"ok": True, "segundos": minutos_de_inatividade(request.env) * 60})

    @http.route(AREA + "/sair", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta(precisa_unidade=False)
    def gz_rc_sair(self, ator, **kw):
        """"Não é você? Sair": POST com o token do formulário (um GET de outro site não desloga)."""
        self._gz_log()._gz_registrar("saiu", empresa=ator.unidade or None)
        request.session.logout(keep_db=True)
        return request.redirect("/web/login", code=303)
