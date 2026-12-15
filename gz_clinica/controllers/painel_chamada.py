# -*- coding: utf-8 -*-
import base64
import datetime
import hmac
import json
import re
import time

import pytz

from odoo import http
from odoo.http import request

TZ_PADRAO = "America/Sao_Paulo"



def _logo_data_uri(valor):
    """Imagem pronta para `src`, com o tipo certo (26/09/2026).

    O campo Binary do Odoo JÁ devolve base64; o código codificava de novo,
    e o navegador recebia texto em vez de imagem — o logo aparecia
    quebrado no totem E na TV. O tipo é detectado (PNG, JPG, SVG...),
    porque o prefixo fixo "image/png" também quebraria um logo SVG."""
    if not valor:
        return False
    from odoo.tools.mimetypes import guess_mimetype
    texto = valor.decode() if isinstance(valor, bytes) else valor
    try:
        tipo = guess_mimetype(base64.b64decode(texto), default="image/png")
    except Exception:
        return False
    return "data:%s;base64,%s" % (tipo, texto)


def _cor(valor, padrao):
    """Só aceita cor hexadecimal — o valor vai direto para o CSS."""
    valor = (valor or "").strip()
    return valor if re.fullmatch(r"#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?", valor) else padrao


def _texto_sobre(cor_hex):
    """Preto ou branco sobre `cor_hex`, pelo contraste (luminância WCAG)."""
    h = cor_hex.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    canais = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        canais.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    lum = 0.2126 * canais[0] + 0.7152 * canais[1] + 0.0722 * canais[2]
    return "#0b1f33" if lum > 0.4 else "#ffffff"

def _get_company_tz(company):
    """Timezone da filial com fallback seguro. Centralizado aqui pra
    não repetir o hardcode em cada método."""
    try:
        # `sudo()`: o painel roda em rota pública, com token. O usuário
        # público não lê o parceiro da empresa.
        return pytz.timezone(company.sudo().partner_id.tz or TZ_PADRAO)
    except Exception:
        return pytz.timezone(TZ_PADRAO)


def _janela_hoje_utc(company):
    """Retorna (inicio, fim) do dia de HOJE no fuso da filial,
    convertidos pra UTC naive (formato que o ORM espera)."""
    try:
        tz = _get_company_tz(company)
        agora_local = datetime.datetime.now(pytz.utc).astimezone(tz)
        inicio_local = agora_local.replace(hour=0, minute=0, second=0, microsecond=0)
        fim_local = agora_local.replace(hour=23, minute=59, second=59, microsecond=0)
        return (
            inicio_local.astimezone(pytz.utc).replace(tzinfo=None),
            fim_local.astimezone(pytz.utc).replace(tzinfo=None),
        )
    except Exception:
        hoje = datetime.date.today()
        return (
            datetime.datetime.combine(hoje, datetime.time(0, 0, 0)),
            datetime.datetime.combine(hoje, datetime.time(23, 59, 59)),
        )


# Mapa de estado da consulta → rótulo exibido no painel
ESTADO_LABEL = {
    "sala_espera":         "SALA DE ESPERA",
    "aguardando_triagem":  "AGUARDANDO TRIAGEM",
    "em_triagem":          "TRIAGEM",
    "aguardando_medico":   "AGUARDANDO CONSULTA",
    "em_atendimento":      "EM CONSULTA",
}

# Estados que aparecem no painel (finalizada e cancelada somem)
ESTADOS_VISIVEIS = list(ESTADO_LABEL.keys())


def _youtube_embed_url(url: str) -> str:
    """Converte qualquer URL do YouTube para o formato embed correto.

    Aceita:
      https://www.youtube.com/watch?v=ID
      https://youtu.be/ID
      https://www.youtube.com/embed/ID  (já no formato certo)
      https://www.youtube.com/@canal/live  (tentativa)

    Adiciona parâmetros pra funcionar em ambiente corporativo:
      autoplay=1, mute=1 (necessário pra autoplay), loop=1
    """
    if not url:
        return ""

    video_id = None

    # Formato watch?v=
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", url)
    if m:
        video_id = m.group(1)

    # Formato youtu.be/ID
    if not video_id:
        m = re.search(r"youtu\.be/([A-Za-z0-9_-]{11})", url)
        if m:
            video_id = m.group(1)

    # Formato /embed/ID (já correto)
    if not video_id:
        m = re.search(r"/embed/([A-Za-z0-9_-]{11})", url)
        if m:
            video_id = m.group(1)

    if video_id:
        # youtube-nocookie.com evita rastreadores e tem menos bloqueios corporativos
        return (
            f"https://www.youtube-nocookie.com/embed/{video_id}"
            f"?autoplay=1&mute=1&loop=1&playlist={video_id}"
            f"&controls=1&rel=0&modestbranding=1"
        )

    # URL não reconhecida — tenta passar como está (ex: canal ao vivo)
    return url



#: Buscas do totem por aparelho (IP): no máximo BUSCAS_MAX em BUSCAS_JANELA
#: segundos. Em memória, por processo: com 2 workers o teto efetivo dobra —
#: ainda assim barra quem testa CPFs em série.
BUSCAS_MAX = 30
BUSCAS_JANELA = 600
_buscas_totem = {}


def _gz_busca_permitida(chave):
    agora = time.monotonic()
    recentes = [t for t in _buscas_totem.get(chave, ()) if agora - t < BUSCAS_JANELA]
    if len(recentes) >= BUSCAS_MAX:
        _buscas_totem[chave] = recentes
        return False
    recentes.append(agora)
    _buscas_totem[chave] = recentes
    if len(_buscas_totem) > 5000:          # memória limitada
        for k in list(_buscas_totem)[:1000]:
            _buscas_totem.pop(k, None)
    return True

class PainelChamadaController(http.Controller):

    @staticmethod
    def _nome_publico(nome):
        """LGPD: em tela pública, primeiro nome + inicial do sobrenome
        ('João S.'), nunca o nome completo."""
        partes = (nome or "").split()
        if len(partes) >= 2:
            return "%s %s." % (partes[0], partes[-1][0])
        return partes[0] if partes else ""

    def _build_item(self, consulta, sala=""):
        """Monta o dict de exibição de uma consulta no painel."""
        especialidade = (
            consulta.profissional_id.especialidade_id.name
            if consulta.profissional_id and consulta.profissional_id.especialidade_id
            else "—"
        )
        etapa = ESTADO_LABEL.get(consulta.estado, consulta.estado)
        return {
            "paciente":        self._nome_publico(consulta.paciente_id.name),
            "procedimento":    especialidade,
            # Na linha chamada, o DESTINO no lugar da etapa: é o que o
            # paciente precisa saber — para onde ir (26/09/2026).
            "etapa_label":     sala.upper() if sala else etapa,
            "estado":          consulta.estado,
            "em_chamada":      consulta.estado in ("em_triagem", "em_atendimento"),
            "is_odonto":       bool(consulta.is_odontologica),
            "is_preferencial": bool(consulta.is_preferencial),
        }

    def _buscar_fila(self, company):
        """Filas médica e odontológica + chamadas recentes (26/09/2026).

        Mantém o formato da tela original e corrige:
        * SÓ DE HOJE — o filtro era "de hoje OU em andamento", e como tudo
          na TV está em andamento, a data não filtrava nada: consultas de
          dias anteriores ficavam na tela para sempre;
        * o CHAMADO é quem foi chamado por ÚLTIMO (hora real da chamada,
          na fila de chamadas) — antes era o primeiro pela ordem de
          agendamento, e com dois médicos o chamado recente ficava sem
          destaque;
        * o chamado entra SEMPRE na lista — com a fila cheia, o limite
          por consultório podia deixá-lo de fora;
        * `chamadas`: cada chamada com uma CHAVE (registro + hora), para o
          som e a voz. Antes a TV comparava o NOME abreviado: dois
          "João S." no mesmo dia, o segundo não tocava; e chamar de novo
          o mesmo paciente não tocava."""
        env = request.env(su=True)
        hoje_inicio, hoje_fim = _janela_hoje_utc(company)
        agora = datetime.datetime.utcnow()
        Consulta = env["gz.clinica.consulta"]
        dominio = [
            ("company_id", "=", company.id),
            ("estado", "in", ESTADOS_VISIVEIS),
            ("data_hora", ">=", hoje_inicio),
            ("data_hora", "<=", hoje_fim),
        ]
        por_consultorio = company.gz_painel_por_consultorio or 6

        chamadas_fila = env["gz.clinica.fila"].search([
            ("company_id", "=", company.id),
            ("hora_chamada", ">=", agora - datetime.timedelta(minutes=30)),
            ("hora_chamada", "<=", agora + datetime.timedelta(minutes=1)),
        ], order="hora_chamada desc", limit=10)
        ultima_chamada = {}
        for f in chamadas_fila:
            ultima_chamada.setdefault(f.consulta_id.id, f)

        def montar(odonto):
            base = dominio + [("is_odontologica", "=", odonto)]
            em_chamada = Consulta.search(
                base + [("estado", "in", ("em_triagem", "em_atendimento"))])
            chamado = False
            if em_chamada:
                chamado = max(em_chamada, key=lambda c: (
                    ultima_chamada[c.id].hora_chamada
                    if c.id in ultima_chamada else c.hora_checkin or c.data_hora
                    or datetime.datetime.min))
            outros = Consulta.search(
                base + [("id", "!=", chamado.id if chamado else 0)],
                order="is_preferencial desc, data_hora asc",
                limit=por_consultorio - (1 if chamado else 0))
            itens = []
            seq = 1
            item_chamado = None
            if chamado:
                f = ultima_chamada.get(chamado.id)
                sala = (f.consultorio_id.name if f else "") or chamado.consultorio_id.name or ""
                item_chamado = self._build_item(chamado, sala)
                item_chamado["seq"] = "%02d" % seq
                seq += 1
            for c in outros:
                item = self._build_item(c)
                item["seq"] = "%02d" % seq
                seq += 1
                itens.append(item)
            return item_chamado, itens

        chamado_medico, hist_medicos = montar(False)
        chamado_odonto, hist_odonto = montar(True)

        chamadas = []
        for f in chamadas_fila:
            c = f.consulta_id
            sala = f.consultorio_id.name or c.consultorio_id.name or ""
            nome = self._nome_publico(c.paciente_id.name).rstrip(".")
            if f.etapa == "triagem":
                voz = "%s. Triagem%s." % (nome, (", " + sala) if sala else "")
            else:
                voz = "%s. %s." % (nome, sala or "Consulta")
            chamadas.append({
                "chave": "%s-%s" % (f.id, f.hora_chamada.strftime("%Y%m%d%H%M%S")),
                "segundos": int((agora - f.hora_chamada).total_seconds()),
                "voz": voz,
            })
        return {
            "chamado_medico": chamado_medico,
            "hist_medicos": hist_medicos,
            "chamado_odonto": chamado_odonto,
            "hist_odonto": hist_odonto,
            "chamadas": chamadas,
        }

    def _validar_token_totem(self, company, token):
        """Como o do painel, mas token VAZIO não libera (auditoria 22/09).

        A TV só mostra a fila; o totem faz check-in e devolve nome de
        paciente. Filial sem token configurado deixaria o totem público
        de novo — então o totem exige token, ou usuário logado.
        """
        # Token PRÓPRIO do totem (auditoria de 28/09/2026); sem ele, o da TV
        # — para não quebrar totens já instalados. Comparação em tempo
        # constante.
        esperado = (company.gz_checkin_token or company.gz_painel_token or "").strip()
        if esperado and hmac.compare_digest(str(token or ""), esperado):
            return True
        return not request.env.user._is_public()

    def _validar_token_painel(self, company, token):
        """True se o acesso é autorizado.

        O token protege o painel de ser visto de fora da clínica — a
        fila de pacientes é dado de saúde. Mas ele só é exigido quando
        a requisição vem de FORA: quem já está autenticado no Odoo, e
        portanto tem acesso à sala de espera pela interface, não precisa
        provar nada de novo.

        Por que isso importa
        --------------------
        O menu "Link TV Chamadas" apontava para /clinica/painel. No dia
        em que alguém preencheu "Token do Painel" nas configurações, o
        link passou a dar 404 — a rota exigia um token que o link não
        tinha.

        A correção óbvia seria montar a URL com o token no link. Foi o
        que tentei primeiro, e custou caro: ação de servidor, método
        novo, arquivo novo, e três rodadas de menu quebrado. Complicava
        o lado errado.

        O ponto é que o usuário LOGADO nunca deveria precisar do token.
        Ele já passou pela autenticação do Odoo. O token existe para a
        TV, que acessa sem sessão.

        Assim o link simples volta a funcionar para quem opera o
        sistema, e a URL com token continua sendo a da TV — que é o que
        a tela de configuração já documenta.
        """
        token_company = (company.gz_painel_token or "").strip()
        if not token_company:
            return True                      # sem token configurado
        if token == token_company:
            return True                      # a TV, com o token certo
        # Usuário autenticado: já tem acesso à fila pela interface.
        return not request.env.user._is_public()

    @http.route([
        "/clinica/painel",
        "/clinica/painel/<int:company_id>",
        "/clinica/painel/<int:company_id>/<string:token>",
    ], type="http", auth="public", website=False)
    def painel_chamada(self, company_id=None, token=None, **kwargs):
        """Tela pública de chamada — roda em Smart TV.

        URL recomendada: /clinica/painel/<id_filial>/<token>
        O token está em Configurações da Clínica → Token do Painel.
        Sem token válido a página retorna 404 — impede que estranhos
        vejam a fila de pacientes de fora da clínica (LGPD)."""
        env = request.env(su=True)

        if company_id:
            company = env["res.company"].browse(company_id)
            if not company.exists():
                company = env.company
        else:
            company = env.company

        if not self._validar_token_painel(company, token):
            return request.not_found()

        fila = self._buscar_fila(company)
        logo_base64 = _logo_data_uri(company.gz_painel_logo or company.logo)
        som = company.gz_painel_som
        return request.render(
            "gz_clinica.painel_chamada_template",
            {
                **fila,
                "chamadas_json":   json.dumps(fila["chamadas"]),
                "company_id":      company.id,
                "company_name":    company.name,
                "painel_token":    token or "",
                "logo_base64":     logo_base64,
                "frase":           company.gz_painel_frase or "",
                "rodape":          company.gz_painel_rodape or "",
                "voz":             "1" if company.gz_painel_voz else "0",
                "youtube_url":     _youtube_embed_url(
                                       company.gz_painel_youtube_url or ""
                                   ),
                "cor_fundo":       _cor(company.gz_painel_cor_fundo, "#0b1f33"),
                "cor_cabecalho":   _cor(company.gz_painel_cor_cabecalho, "#123049"),
                "cor_destaque":    _cor(company.gz_painel_cor_destaque, "#7fd8c9"),
                "cor_texto":       _cor(company.gz_painel_cor_texto, "#eef3f8"),
                # Só as cores PREENCHIDAS: as vazias caem no padrão do CSS,
                # que é a aparência de antes (26/09/2026).
                "cores_extras":    " ".join(
                    "%s: %s;" % (var, _cor(valor, ""))
                    for var, valor in (
                        ("--gz-cor-tabela", company.gz_painel_cor_tabela),
                        ("--gz-cor-tabela-texto", company.gz_painel_cor_tabela_texto),
                        ("--gz-cor-rodape", company.gz_painel_cor_rodape),
                        ("--gz-cor-rodape-texto", company.gz_painel_cor_rodape_texto),
                        ("--gz-cor-relogio", company.gz_painel_cor_relogio),
                    ) if _cor(valor, "")),
                "titulo_medico":   company.gz_painel_titulo_medico or "CONSULTÓRIO MÉDICO",
                "titulo_odonto":   company.gz_painel_titulo_odonto or "CONSULTÓRIO ODONTOLÓGICO",
                # O Binary JÁ é base64: codificar de novo (como antes) fazia
                # o navegador receber algo que não é áudio — o som nunca
                # tocava (26/09/2026).
                "som_base64":      (som.decode() if isinstance(som, bytes)
                                    else som) or "",
            },
        )

    @http.route("/clinica/painel/poll", type="http", auth="public",
                website=False, methods=["GET"], csrf=False)
    def painel_poll(self, company_id="", token="", **kwargs):
        """Endpoint AJAX leve — retorna só os dados das filas em JSON.
        Chamado pelo JS do painel a cada 8s, sem recarregar a página.
        Valida o mesmo token da página — sem ele, 404 (anti-enumeração)."""
        env = request.env(su=True)
        try:
            company = env["res.company"].browse(int(company_id))
            if not company.exists():
                company = env.company
        except (ValueError, TypeError):
            company = env.company

        if not self._validar_token_painel(company, token):
            return request.not_found()

        fila = self._buscar_fila(company)
        return request.make_json_response(fila)

    # ═══════════════════════════════════════════════════════════════
    # AUTO CHECK-IN — Totem / Tablet público
    # ═══════════════════════════════════════════════════════════════

    @http.route([
        "/clinica/autocheckin",
        "/clinica/autocheckin/<int:company_id>",
        "/clinica/autocheckin/<int:company_id>/<string:token>",
    ], type="http", auth="public", website=False)
    def autocheckin_page(self, company_id=None, token=None, **kwargs):
        """Página pública de auto check-in. O paciente digita o CPF,
        vê os dados da consulta agendada e confirma a chegada.
        Como o painel TV, aceita /<id_da_filial> na URL pra fixar
        o totem numa filial específica."""
        env = request.env(su=True)
        if company_id:
            company = env["res.company"].browse(company_id)
            if not company.exists():
                company = env.company
        else:
            company = env.company
        # TOKEN DO APARELHO (22/09/2026) — o mesmo do painel da TV.
        #
        # O totem era público na internet: a busca devolvia nome,
        # profissional e convênio de quem tivesse consulta no dia, e a
        # confirmação aceitava QUALQUER id — bastava percorrer 1, 2, 3
        # para fazer "check-in" de pacientes de qualquer dia e filial e
        # colher os nomes. Quem se consulta com quem é dado de saúde.
        # O totem é aparelho da clínica, como a TV: prova que é ele com
        # o token da filial (`gz_painel_token`), e usuário logado segue
        # entrando sem ele.
        if not self._validar_token_totem(company, token):
            return request.not_found()
        logo_base64 = _logo_data_uri(
            company.gz_checkin_logo or company.gz_painel_logo or company.logo)
        cor_botao = _cor(company.gz_painel_cor_botao,
                         _cor(company.gz_painel_cor_destaque, "#7fd8c9"))
        return request.render(
            "gz_clinica.autocheckin_template",
            {
                "token": token or "",
                "company_name": company.name,
                "company_id": company.id,
                "logo_base64": logo_base64,
                # As cores do PAINEL (26/09/2026): o totem e a TV ficam
                # lado a lado na recepção e agora falam a mesma língua.
                # Cores do TOTEM; em branco, as da TV (26/09/2026).
                "cor_fundo": _cor(company.gz_checkin_cor_fundo,
                                  _cor(company.gz_painel_cor_fundo, "#0b1f33")),
                "cor_cabecalho": _cor(company.gz_checkin_cor_barra,
                                      _cor(company.gz_painel_cor_cabecalho, "#123049")),
                "cor_tecla": _cor(company.gz_checkin_cor_tecla,
                                  _cor(company.gz_painel_cor_cabecalho, "#123049")),
                "cor_destaque": _cor(company.gz_painel_cor_destaque, "#7fd8c9"),
                "cor_texto": _cor(company.gz_checkin_cor_texto,
                                  _cor(company.gz_painel_cor_texto, "#eef3f8")),
                "cor_botao": cor_botao,
                "cor_botao_texto": _texto_sobre(cor_botao),
                "titulo_barra": company.gz_checkin_titulo_barra or company.name,
                "boas_vindas": company.gz_checkin_boas_vindas or "Bem-vindo",
                "instrucao": (company.gz_checkin_instrucao
                              or "Digite seu CPF para confirmar a chegada"),
                "texto_botao": company.gz_checkin_texto_botao or "Continuar",
                "texto_abaixo": company.gz_checkin_texto_abaixo or "",
            },
        )

    @http.route("/clinica/autocheckin/buscar", type="http", auth="public",
                website=False, methods=["POST"], csrf=False)
    def autocheckin_buscar(self, cpf="", company_id="", token="", **kwargs):
        """Busca consultas agendadas pro CPF informado — SOMENTE da
        filial do totem e SOMENTE do dia de hoje (fuso da empresa)."""
        env = request.env(su=True)

        # Limpar CPF — só dígitos
        cpf_limpo = re.sub(r"\D", "", cpf.strip())
        if len(cpf_limpo) != 11:
            return request.make_json_response(
                {"ok": False, "erro": "CPF inválido. Digite os 11 números."}
            )

        # Resolver filial do totem
        try:
            company = env["res.company"].browse(int(company_id))
            if not company.exists():
                company = env.company
        except (ValueError, TypeError):
            company = env.company
        if not self._validar_token_totem(company, token):
            return request.make_json_response(
                {"ok": False, "erro": "Totem não autorizado."}, status=403)
        # Limite de buscas (auditoria de 28/09/2026): com o token em mãos,
        # testar CPFs em série revelaria quem é paciente e quem tem
        # consulta hoje. Um totem de verdade faz uma busca por paciente.
        if not _gz_busca_permitida(request.httprequest.remote_addr or "?"):
            return request.make_json_response(
                {"ok": False, "erro": "Muitas buscas em pouco tempo. Aguarde alguns "
                 "minutos ou procure a recepção."}, status=429)

        # Buscar paciente pelo CPF — normalizando o vat armazenado,
        # que pode estar formatado (123.456.789-09) pelo l10n_br.
        # Comparação dígito-a-dígito via SQL regexp_replace evita
        # carregar todos os partners na memória (e usa o índice
        # funcional res_partner_gz_cpf_digits_idx).
        env.cr.execute(
            """
            SELECT id FROM res_partner
             WHERE is_paciente = TRUE
               AND vat IS NOT NULL
               AND regexp_replace(vat, '\\D', '', 'g') = %s
             LIMIT 2
            """,
            (cpf_limpo,),
        )
        linhas = env.cr.fetchall()
        if not linhas:
            return request.make_json_response(
                {"ok": False, "erro": "Nenhum paciente encontrado com esse CPF."}
            )
        if len(linhas) > 1:
            return request.make_json_response(
                {"ok": False,
                 "erro": "Há mais de um cadastro com este CPF. "
                         "Dirija-se à recepção para atendimento."}
            )
        parceiro = env["res.partner"].browse(linhas[0][0])

        # "Hoje" no fuso da empresa (não UTC do servidor)
        inicio_utc, fim_utc = _janela_hoje_utc(company)

        consultas = env["gz.clinica.consulta"].search(
            [
                ("paciente_id", "=", parceiro.id),
                ("estado", "=", "agendada"),
                ("company_id", "=", company.id),
                ("data_hora", ">=", inicio_utc.strftime("%Y-%m-%d %H:%M:%S")),
                ("data_hora", "<=", fim_utc.strftime("%Y-%m-%d %H:%M:%S")),
            ],
            order="data_hora asc",
            limit=5,
        )
        if not consultas:
            return request.make_json_response(
                {"ok": False,
                 "erro": "Nenhuma consulta agendada para hoje nesta unidade. "
                         "Em caso de dúvida, procure a recepção."}
            )

        resultado = []
        tz = _get_company_tz(company)
        rotulos_tipo = dict(
            consultas._fields["tipo_visita"]._description_selection(env))
        for c in consultas:
            dh_local = (
                pytz.utc.localize(c.data_hora).astimezone(tz)
                if c.data_hora else None
            )
            # TELA PÚBLICA (26/09/2026): só o que o paciente precisa para
            # se reconhecer — sem o convênio (assunto do balcão) e com o
            # tipo pelo RÓTULO ("Consulta"), não pelo valor técnico.
            resultado.append({
                "id": c.id,
                "hora": dh_local.strftime("%H:%M") if dh_local else "",
                "data": dh_local.strftime("%d/%m") if dh_local else "",
                "profissional": c.profissional_id.name or "",
                "consultorio": c.consultorio_id.name or "",
                "tipo": (c.tipo_consulta_id.name
                         or rotulos_tipo.get(c.tipo_visita, "") or ""),
            })

        return request.make_json_response({
            "ok": True,
            # Só o PRIMEIRO nome: a fila atrás do paciente lê a tela.
            "paciente_nome": (parceiro.name or "").split()[0]
            if parceiro.name else "",
            "consultas": resultado,
        })

    @http.route("/clinica/autocheckin/confirmar", type="http", auth="public",
                website=False, methods=["POST"], csrf=False)
    def autocheckin_confirmar(self, consulta_id="", cpf="", company_id="",
                              token="", **kwargs):
        """Confirma o check-in — da consulta DESTE CPF, HOJE, NESTA filial.

        Antes aceitava qualquer `consulta_id`, de qualquer dia e filial,
        sem conferir o CPF digitado. Agora vale o mesmo recorte da busca:
        a confirmação não pode alcançar o que a busca não mostraria.
        """
        env = request.env(su=True)
        try:
            cid = int(consulta_id)
            company = env["res.company"].browse(int(company_id)).exists()
        except (ValueError, TypeError):
            return request.make_json_response(
                {"ok": False, "erro": "Consulta inválida."}
            )
        if not company or not self._validar_token_totem(company, token):
            return request.make_json_response(
                {"ok": False, "erro": "Totem não autorizado."}, status=403)
        cpf_limpo = re.sub(r"\D", "", cpf or "")
        inicio_utc, fim_utc = _janela_hoje_utc(company)
        consulta = env["gz.clinica.consulta"].browse(cid).exists()
        valida = bool(
            consulta
            and len(cpf_limpo) == 11
            and consulta.company_id == company
            and re.sub(r"\D", "", consulta.paciente_id.vat or "") == cpf_limpo
            and consulta.data_hora
            and inicio_utc <= consulta.data_hora <= fim_utc
        )
        if not valida:
            # A MESMA resposta para "não existe" e "não é sua": responder
            # diferente diria a quem testa ids que a consulta existe.
            return request.make_json_response(
                {"ok": False, "erro": "Consulta não encontrada."}
            )

        # M6: trava a linha no banco — dois toques simultâneos em
        # tablets diferentes não passam ambos pela verificação de
        # estado. O segundo espera o lock e já vê o estado atualizado.
        try:
            env.cr.execute(
                "SELECT id FROM gz_clinica_consulta WHERE id = %s FOR UPDATE NOWAIT",
                (cid,),
            )
        except Exception:
            return request.make_json_response(
                {"ok": False,
                 "erro": "Check-in em processamento. Aguarde um instante."}
            )
        consulta.invalidate_recordset(["estado"])

        if consulta.estado != "agendada":
            return request.make_json_response(
                {"ok": False, "erro": "Esta consulta já teve check-in ou foi cancelada."}
            )

        # Realizar o check-in (mesmo método usado pelo wizard manual)
        consulta.action_fazer_checkin(observacao="Auto check-in (totem)")
        consulta.invalidate_recordset(["estado", "hora_checkin"])
        # POSIÇÃO NA FILA (26/09/2026): pacientes do MESMO profissional que
        # chegaram antes e ainda não foram atendidos, mais este. Sem
        # estimativa de minutos: sem histórico de duração, errar o tempo
        # irrita mais do que não o mostrar.
        posicao = 1 + env["gz.clinica.consulta"].search_count([
            ("id", "!=", consulta.id),
            ("company_id", "=", company.id),
            ("profissional_id", "=", consulta.profissional_id.id),
            ("estado", "in", ("sala_espera", "aguardando_triagem",
                               "em_triagem", "aguardando_medico")),
            ("hora_checkin", "<=", consulta.hora_checkin
             or datetime.datetime.utcnow()),
        ])
        return request.make_json_response({
            "ok": True,
            "mensagem": "CHECK-IN CONCLUÍDO",
            "paciente": (consulta.paciente_id.name or "").split()[0]
            if consulta.paciente_id.name else "",
            "consulta": consulta.name,
            "posicao": posicao,
            "profissional": consulta.profissional_id.name or "",
            "consultorio": consulta.consultorio_id.name or "",
        })
