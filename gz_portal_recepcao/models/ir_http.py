# -*- coding: utf-8 -*-
"""A sessão da Gestão de Contratos fecha depois de N minutos sem uso (A2: configurável; padrão 120
desde 11/11/2026 — PRD-6/Q12: era 30, o balcão usa a área em intervalos e refazia o login várias vezes
por dia),
SÓ para a sessão da área — o parâmetro global do Odoo (`sessions.max_inactivity_seconds`, 7 dias)
não muda (valeria para associados e equipe interna; parecer 06 §5.1).

Funciona no servidor, sem JavaScript (o contador do topo é só a cara disso): a porta da área marca
a sessão (`CHAVE_ULTIMO`, a hora do último uso); a partir daí, TODA requisição autenticada daquela
sessão — a área, o `/my`, o RPC (`/web/dataset/call_kw`) — confere o tempo ANTES da autenticação:
passou do limite, rota `auth="user"` recebe a "sessão expirada" do núcleo (vai ao login; o núcleo
sai e troca o `session_id`), e as outras seguem sem login. Sessão de quem não é da área nunca tem a
marca: nada muda para ela.
"""
import time

from odoo import api, models
from odoo.http import SESSION_ROTATION_EXCLUDED_PATHS, SESSION_ROTATION_INTERVAL, \
    SESSION_ROTATION_INTERVAL_HEADER_SKIP, SessionExpiredException, request, root

CHAVE_ULTIMO = "gz_rc_ultimo"
CHAVE_REGISTRADO = "gz_rc_expirou"
PARAMETRO = "gz_portal_recepcao.inatividade_minutos"
PADRAO_MINUTOS = 120
#: o padrão de fábrica anterior (até 19.0.6.25.0): a migração troca só este valor
PADRAO_ANTIGO = 30
MINIMO_MINUTOS, MAXIMO_MINUTOS = 5, 480
#: regravar a marca no máximo a cada 20 s (cada gravação regrava a sessão no disco)
TOQUE_SEGUNDOS = 20


def minutos_de_inatividade(env):
    """O limite configurado, entre 5 e 480 minutos; inválido ou vazio, o padrão (120)."""
    valor = env["ir.config_parameter"].sudo().get_param(PARAMETRO, "")
    try:
        minutos = int(str(valor).strip())
    except (TypeError, ValueError):
        return PADRAO_MINUTOS
    return min(max(minutos, MINIMO_MINUTOS), MAXIMO_MINUTOS)


def trocar_padrao_antigo(env):
    """PRD-6 (Q12, 11/11/2026): o parâmetro é gravado `noupdate` (o valor que o dono escolhe não
    volta num -u) — então a mudança do padrão não chega sozinha às bases instaladas. Troca o 30 de
    fábrica pelo padrão novo; valor que alguém escolheu (qualquer outro) fica. Devolve True se
    trocou."""
    icp = env["ir.config_parameter"].sudo()
    if str(icp.get_param(PARAMETRO, "")).strip() != str(PADRAO_ANTIGO):
        return False
    icp.set_param(PARAMETRO, str(PADRAO_MINUTOS))
    return True


class IrHttpRecepcao(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _authenticate(cls, endpoint):
        cls._gz_rc_conferir_inatividade(endpoint)
        return super()._authenticate(endpoint)

    @classmethod
    def _gz_rc_conferir_inatividade(cls, endpoint):
        """Passou do tempo sem uso: rota `auth="user"` recebe a "sessão expirada" do próprio núcleo
        (que sai, troca o `session_id` e grava a sessão vazia: `HttpDispatcher.handle_error`); nas
        outras (o login, as páginas públicas) a sessão sai aqui e a requisição segue sem login."""
        sessao = request.session
        ultimo = sessao.get(CHAVE_ULTIMO)
        if sessao.uid is None or not isinstance(ultimo, (int, float)):
            return
        if time.time() - ultimo <= minutos_de_inatividade(request.env) * 60:
            return
        uid = sessao.uid
        if not sessao.get(CHAVE_REGISTRADO) and not request.env.cr.readonly:
            # O fato vai para o registro (como o usuário que saiu: a linha é dele) num cursor
            # PRÓPRIO: a "sessão expirada" desfaz a transação da requisição (o registro gravado nela
            # sumiria — parecer 06 §10, item 16). Uma vez por sessão (o RPC não troca a sessão e
            # repetiria a cada chamada). Na réplica (cursor só leitura), nada se grava.
            with request.env.registry.cursor() as cursor:
                api.Environment(cursor, uid, {})["gz.recepcao.log"]._gz_registrar("expirou")
            sessao[CHAVE_REGISTRADO] = True
            root.session_store.save(sessao)
        if endpoint.routing.get("auth") in ("user", "bearer"):
            raise SessionExpiredException("Session expired")
        sessao.logout(keep_db=True)
        request.env = api.Environment(request.env.cr, None, sessao.context)

    @classmethod
    def _post_dispatch(cls, response):
        cls._gz_rc_unidade_do_disco()
        super()._post_dispatch(response)

    @classmethod
    def _gz_rc_unidade_do_disco(cls):
        """2611b (item 7 do MD de 01/11): o núcleo grava a sessão INTEIRA no fim da requisição
        (`Request._save_session`, logo depois deste `_post_dispatch`); quem termina por último
        vence. Uma requisição da área que começou ANTES da escolha da unidade (a foto da ficha, a
        outra aba) e terminou DEPOIS — e mudou a sessão (a marca de uso, a cada 20 s) — gravava a
        unidade velha por cima. Aqui, só na sessão da área e só na requisição que NÃO escolheu nem
        tirou a unidade:

        * o disco tem a sessão (o mesmo `uid`): grava a unidade que está NO DISCO;
        * o disco não tem mais a sessão (a troca de unidade, ou o "Sair" em outra aba, trocou o
          `session_id`): esta requisição é de uma sessão que acabou — não grava nada (senão ela
          recriaria a sessão velha e mandaria o cookie dela de volta ao navegador).

        Obra 0811 (BUG-02, item 7): roda sempre que o núcleo VAI gravar — a sessão suja OU a
        rotação SUAVE de 3 h vencida (`_gz_rc_vai_gravar`: esse ramo do núcleo não olha
        `is_dirty`, regrava o sid velho com o `uid` e manda o cookie de um sid novo). Sessão que
        acabou: `can_save = False`, a marca do próprio núcleo (`Request._save_session` sai na 1ª
        linha: nem arquivo, nem cookie). Zerar `is_dirty` não bastava para a rotação suave."""
        from ..controllers.area import CHAVE
        sessao = request.session
        if not sessao.can_save or sessao.uid is None or sessao.should_rotate \
                or getattr(request, "gz_rc_mexeu_unidade", False) \
                or (CHAVE not in sessao and CHAVE_ULTIMO not in sessao) \
                or not cls._gz_rc_vai_gravar(sessao):
            return
        disco = root.session_store.get(sessao.sid)
        if disco.get("uid") is None:
            sessao.can_save = False
            return
        if disco.get("uid") != sessao.uid:
            return
        no_disco = disco.get(CHAVE)
        if no_disco == sessao.get(CHAVE):
            return
        if no_disco is None:
            sessao.pop(CHAVE, None)
        else:
            sessao[CHAVE] = no_disco

    @classmethod
    def _gz_rc_vai_gravar(cls, sessao):
        """O `Request._save_session` do núcleo (`odoo/http.py`) vai gravar esta sessão? Suja, ou
        logada com a rotação suave vencida (`create_time` + `SESSION_ROTATION_INTERVAL`, fora dos
        caminhos e do cabeçalho que o núcleo exclui) — as mesmas condições do núcleo (aqui a sessão
        suja vem primeiro; como é um OU, dá no mesmo)."""
        if sessao.is_dirty:
            return True
        criada = sessao.get("create_time")
        return bool(sessao.uid and isinstance(criada, (int, float))
                    and time.time() >= criada + SESSION_ROTATION_INTERVAL
                    and request.httprequest.path not in SESSION_ROTATION_EXCLUDED_PATHS
                    and not request.httprequest.headers.get(SESSION_ROTATION_INTERVAL_HEADER_SKIP))

    @classmethod
    def _gz_rc_tocar(cls):
        """A porta marca o uso da área (e começa a contar, na primeira vez)."""
        sessao = request.session
        agora = time.time()
        ultimo = sessao.get(CHAVE_ULTIMO)
        if not isinstance(ultimo, (int, float)) or agora - ultimo >= TOQUE_SEGUNDOS:
            sessao[CHAVE_ULTIMO] = agora
        return minutos_de_inatividade(request.env) * 60
