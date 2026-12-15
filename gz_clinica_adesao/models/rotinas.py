# -*- coding: utf-8 -*-
"""Rotinas por tempo do autoatendimento e o resumo diário aos responsáveis.

Fundação do upgrade do autoatendimento (onda a0, 15/10/2026; decisao_admin §2.4, §2.6): os
campos estão declarados aqui. Tarefa AD2R (onda a2; §3 A10, F8, D4'; decisão 9):

* `_cron_lembretes` (a cada hora) — lembrete de ASSINATURA (termo a assinar, também no caso
  misto, depois de `gz_adesao_lembrete_assinatura_horas` desde o envio ou o último contato com o
  link, até `gz_adesao_lembretes_assinatura_max`), de DOCUMENTOS (cadastro sem as fotos ou pedido
  de documento sem resposta, `gz_adesao_docs_lembrete_horas`, até `gz_adesao_docs_lembretes_max`)
  e a CONFERÊNCIA ATRASADA ao associado (uma vez, 24 h depois do prazo; o momento nasce
  desligado). Tudo pela fila (`_gz_avisar`): a janela de horário LOCAL da unidade, a repetição e
  o aviso de não entregue são dela. Anti-spam: uma mensagem por tempo de cada vez por pedido, com
  pelo menos `INTERVALO_MINIMO_HORAS` entre elas;
* `_cron_resumo_diario` (a cada hora) — por unidade, em dia útil (seg.–sex.), a partir da hora
  local do resumo, uma vez por dia (`gz_adesao_resumo_em`): e-mail pelo template aos responsáveis
  e um WhatsApp curto (`resp_resumo`, pela fila) a cada responsável com celular. Lista vazia: nada
  sai. Os atrasados se repetem todo dia enquanto estiverem atrasados (F8);
* `_gz_optout_em_processo` — chamado pelo gancho `wl.consent._wl_apos_opt_out`
  (models/whatsapp_mkt.py): o celular de um pedido aberto pediu para sair → `optout_em`, nota e
  notificação no pedido, atividade aos responsáveis da unidade, e o resumo do dia seguinte (D4').

Onda c1 (FC3, 17/10/2026; auditoria funcional 1710b):
* `_cron_encerrar_sem_assinatura` (a cada hora; M1, decisão do dono "encerra sozinho em 30
  dias") — o pedido com o termo sem assinatura há `gz_adesao_encerrar_dias` dias (da unidade;
  padrão 30; 0 = nunca) se encerra pelo caminho de sempre (`_gz_encerrar`, momento "cancelado"), o
  associado recebe o motivo "o prazo terminou; refaça quando quiser", o CPF fica livre e as fotos
  entram na limpeza dos encerrados. Conta desde a última vez que o termo foi (re)enviado, alterado ou
  pedido de novo;
* resumo: "Termo sem assinatura" some com 0 dias (B2); "Aviso não entregue" não lista pedido
  encerrado (B1).

Entrega 1710c (FC5, reauditoria da c1): a mensagem do encerramento automático espera a janela de
horário da unidade (N2; o encerramento pela equipe continua saindo na hora) e, com outro pedido
aberto do mesmo CPF (par antigo), o encerramento é calado — só a nota (N10).
"""
import logging
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.tools import html_escape

from odoo.addons.gz_base import dias_uteis
# Obra 0811 (ENG-CONTATO §2.2): a comparação do celular mora no núcleo; continua importável daqui
# (a Gestão de Contratos a importa deste arquivo).
from odoo.addons.gz_clinica.models.contato import chave_celular  # noqa: F401

from .adesao import TERMO_FORA
from .mensagens import CONTEXTO_AUTOMATICO

_logger = logging.getLogger(__name__)

#: pedido em andamento: a assinar ou na conferência
ABERTOS = ("aguardando_assinatura", "pendente")
#: termo que já não pede assinatura (assinado, ou fora: cancelado, recusado, dispensado)
TERMO_SEM_ASSINAR = ("assinado",) + TERMO_FORA
#: mensagens que o RELÓGIO dispara (e não um ato): entre duas, no mesmo pedido, ao menos isto
POR_TEMPO = ("assinar_lembrete", "documentos_faltam", "conferencia_atrasada")
INTERVALO_MINIMO_HORAS = 2
#: o que conta como o último contato com o link, para o intervalo de cada lembrete
CONTATO_ASSINATURA = ("recebido", "assinar", "assinar_lembrete")
CONTATO_DOCUMENTOS = ("documentos_faltam", "documento_pedido")
#: "Ainda na conferência" ao associado: uma vez, 24 h depois do prazo (decisao_admin §2.9)
ATRASADA_AVISO_HORAS = 24
#: envio que não saiu nem vai sair: não conta como contato
_NAO_SAIU = ("cancelado", "desligado")
#: itens por lista no e-mail do resumo (o resto vira "e mais N")
RESUMO_ITENS_MAX = 50
#: "Pediu para sair" no resumo: desde o último resumo, e ao menos as últimas 24 h
RESUMO_OPTOUT_HORAS = 24


class ResCompanyRotinas(models.Model):
    _inherit = "res.company"

    gz_adesao_encerrar_dias = fields.Integer(
        "Encerrar sem assinatura depois de (dias)", default=30,
        help="O pedido com o termo sem assinatura há estes dias se encerra sozinho: o associado "
             "recebe \"o prazo terminou; refaça quando quiser\", o CPF fica livre para um pedido "
             "novo e as fotos entram na limpeza dos encerrados. Conta desde o último envio do "
             "termo (ou alteração do pedido). 0 = nunca.")


class ResConfigSettingsRotinas(models.TransientModel):
    _inherit = "res.config.settings"

    gz_adesao_encerrar_dias = fields.Integer(
        related="company_id.gz_adesao_encerrar_dias", readonly=False,
        help="O pedido com o termo sem assinatura há estes dias se encerra sozinho (0 = nunca).")


class GzClinicaAdesaoRotinas(models.Model):
    _inherit = "gz.clinica.adesao"

    assinatura_lembretes = fields.Integer(
        "Lembretes de assinatura", readonly=True, copy=False,
        help="Lembretes de assinatura já enviados.")
    docs_lembretes = fields.Integer(
        "Lembretes de documentos", readonly=True, copy=False,
        help="Lembretes de documentos já enviados.")
    optout_em = fields.Datetime(
        "Pediu para sair em", readonly=True, copy=False,
        help="O celular do pedido pediu para sair (SAIR/PARAR): a divulgação para; as mensagens "
             "deste pedido continuam. A equipe foi avisada.")

    # ── Lembretes ao associado ──────────────────────────────────────────
    @api.model
    def _cron_lembretes(self, limite=200):
        """Rotina "Autoatendimento: lembretes ao associado", a cada hora.

        Por unidade (a configuração é dela), no máximo `limite` lembretes registrados por rodada;
        cada pedido isolado por savepoint (um que estoura não para os demais). Só registra na
        fila: quem envia, na janela local da unidade, é `_cron_envios`."""
        agora = fields.Datetime.now()
        feitos = 0
        unidades = self.sudo()._read_group(
            [("estado", "in", ABERTOS), ("company_id", "!=", False)], ["company_id"])
        for (empresa,) in unidades:
            if feitos >= limite:
                break
            for pedido, momento in self._gz_lembretes_candidatos(empresa, agora, limite - feitos):
                try:
                    with self.env.cr.savepoint():
                        if pedido._gz_lembrar(momento, agora):
                            feitos += 1
                except Exception:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception("GZ autoatendimento: o lembrete %s de %s falhou",
                                      momento, pedido.name)
                if feitos >= limite:
                    break
        return feitos

    @api.model
    def _gz_lembretes_candidatos(self, empresa, agora, teto):
        """[(pedido, momento)] que a unidade talvez deva lembrar agora — o banco separa pela
        configuração da unidade (com teto); `_gz_lembrar` confere cada um."""
        Adesao = self.sudo().with_company(empresa)
        empresa = empresa.sudo()
        unidade = [("company_id", "=", empresa.id)]
        candidatos = []

        def ligado(momento):
            # Desligado na unidade: nem procura (os mesmos pedidos voltariam toda hora e
            # gastariam o teto); ao ligar, voltam a valer.
            return empresa._gz_adesao_mensagem(momento)["ativo"]

        horas, maximo = (empresa.gz_adesao_lembrete_assinatura_horas,
                         empresa.gz_adesao_lembretes_assinatura_max)
        if horas > 0 and maximo > 0 and ligado("assinar_lembrete"):
            a_assinar = ["|",
                         ("termo_ids", "any", [("estado", "not in", TERMO_SEM_ASSINAR)]),
                         ("contrato_id", "any", [("estado", "not in", TERMO_SEM_ASSINAR)])]
            dominio = unidade + [("estado", "in", ABERTOS), ("termo_alerta", "=", False),
                                 ("assinatura_lembretes", "<", maximo)] + a_assinar \
                + self._gz_dominio_enviado_ate(agora - timedelta(hours=horas))
            candidatos += [(p, "assinar_lembrete")
                           for p in Adesao.search(dominio, order="id", limit=teto)]
        horas, maximo = empresa.gz_adesao_docs_lembrete_horas, empresa.gz_adesao_docs_lembretes_max
        if horas > 0 and maximo > 0 and ligado("documentos_faltam"):
            # FM2 (2110a): a selfie só falta com a chave "Pedir selfie" da unidade ligada (sem ela, o
            # pedido sem selfie entrava aqui toda hora e ocupava o teto sem lembrete a mandar); quem
            # escolheu "Levo na recepção" não recebe o lembrete de documentos.
            partes = [[("foto_conta", "=", False)], [("foto_documento", "=", False)],
                      # 2010c: o verso só falta com o documento RG (`_gz_fotos_exigidas`)
                      ["&", ("tipo_documento", "=", "rg"), ("foto_documento_verso", "=", False)]]
            if empresa.gz_adesao_pedir_selfie:
                partes.append([("foto_selfie", "=", False)])
            faltam = ["|", ("documentos_pendentes", "=", True), "&", ("tipo", "=", "cadastro")] \
                + ["|"] * (len(partes) - 1) + [termo for parte in partes for termo in parte]
            dominio = unidade + [("estado", "in", ABERTOS), ("docs_lembretes", "<", maximo),
                                 ("docs_escolha", "!=", "recepcao")] \
                + faltam + self._gz_dominio_enviado_ate(agora - timedelta(hours=horas))
            candidatos += [(p, "documentos_faltam")
                           for p in Adesao.search(dominio, order="id", limit=teto)]
        dominio = unidade + [
            ("estado", "=", "pendente"), ("atrasada", "=", True),
            ("prazo_em", "<=", agora - timedelta(hours=ATRASADA_AVISO_HORAS)),
            ("envio_ids", "not any", [("momento", "=", "conferencia_atrasada")])]
        candidatos += [(p, "conferencia_atrasada")
                       for p in Adesao.search(dominio, order="id", limit=teto)]
        return candidatos

    @api.model
    def _gz_dominio_enviado_ate(self, limite):
        """Pedido enviado até `limite`: o 1º envio (carimbo estável) ou, sem ele, "Na
        conferência desde"."""
        return ["|", ("primeiro_envio_em", "<=", limite),
                "&", ("primeiro_envio_em", "=", False), ("enviada_em", "<=", limite)]

    def _gz_quando_saiu(self, momentos):
        """Quando saiu (ou vai sair) a última mensagem destes momentos, ou False. O envio que
        não saiu nem vai sair (cancelado, desligado) não conta. Pela busca (e não pelo
        `envio_ids` em cache): o lembrete registrado nesta mesma rodada já conta."""
        self.ensure_one()
        envios = self.env["gz.clinica.adesao.envio"].sudo().search(
            [("adesao_id", "=", self.id), ("momento", "in", list(momentos)),
             ("estado", "not in", _NAO_SAIU)], order="id desc", limit=100)
        quando = [envio.enviado_em or envio.proxima_em or envio.create_date for envio in envios]
        return max(quando) if quando else False

    def _gz_por_tempo_recente(self, agora):
        """Uma mensagem por tempo saiu há menos de `INTERVALO_MINIMO_HORAS` (ou ainda espera a
        janela): a próxima aguarda — anti-spam do parecer do funil."""
        self.ensure_one()
        ultima = self._gz_quando_saiu(POR_TEMPO)
        return bool(ultima) and ultima > agora - timedelta(hours=INTERVALO_MINIMO_HORAS)

    def _gz_lembrete_previsto(self, momento, agora):
        """Quando o lembrete `momento` deste pedido é devido, SEM gravar nada (FP1, gancho H5):
        (quando, False) — `quando` <= `agora` quer dizer "devido agora" — ou (False, motivo) quando
        não há lembrete a esperar. Motivos: "desligado" (na unidade, ou intervalo 0),
        "sem_termo" (nada a assinar, ou termo recusado/vencido), "sem_documentos" (nada falta,
        ou "Levo na recepção") e "maximo" (já mandou o máximo). É a conta do `_gz_lembrar`, que a
        usa: o previsto e o registrado nunca divergem."""
        self.ensure_one()
        pedido = self.sudo()
        empresa = pedido._gz_empresa()
        ligado = empresa._gz_adesao_mensagem(momento)["ativo"]
        intervalo = timedelta(hours=INTERVALO_MINIMO_HORAS)
        if momento == "conferencia_atrasada":
            # Uma vez por pedido; com o momento desligado, o envio nasce "desligado" (registrado).
            ultima = pedido._gz_quando_saiu(POR_TEMPO) if ligado else False
            if ultima and ultima > agora - intervalo:
                return ultima + intervalo, False
            return agora, False
        if not ligado:
            # Desligado na unidade: nem registra nem gasta o máximo (volta a valer ao ligar).
            return False, "desligado"
        if momento == "assinar_lembrete":
            if pedido.termo_alerta or not pedido._gz_termos().filtered(
                    lambda c: c.estado != "assinado"):
                return False, "sem_termo"
            horas, contatos, contador = (empresa.gz_adesao_lembrete_assinatura_horas,
                                         CONTATO_ASSINATURA, "assinatura_lembretes")
            maximo = empresa.gz_adesao_lembretes_assinatura_max
        else:
            if not (pedido._gz_faltam_documentos() or pedido.documentos_pendentes) \
                    or pedido.docs_escolha == "recepcao":
                return False, "sem_documentos"
            horas, contatos, contador = (empresa.gz_adesao_docs_lembrete_horas,
                                         CONTATO_DOCUMENTOS, "docs_lembretes")
            maximo = empresa.gz_adesao_docs_lembretes_max
        if horas <= 0:
            return False, "desligado"
        if pedido[contador] >= maximo:
            return False, "maximo"
        referencias = [pedido.primeiro_envio_em or pedido.enviada_em,
                       pedido._gz_quando_saiu(contatos)]
        referencia = max([r for r in referencias if r] or [agora])
        quando = referencia + timedelta(hours=horas)
        # Anti-spam do parecer do funil: nenhuma mensagem por tempo a menos de
        # `INTERVALO_MINIMO_HORAS` da anterior (ou da que ainda espera a janela).
        ultima = pedido._gz_quando_saiu(POR_TEMPO)
        if ultima:
            quando = max(quando, ultima + intervalo)
        return quando, False

    def _gz_lembrar(self, momento, agora):
        """Registra na fila o lembrete `momento` deste pedido, se ele ainda é devido agora.
        Devolve True quando registrou. A conta é a de `_gz_lembrete_previsto` (FP1, H5)."""
        self.ensure_one()
        pedido = self.sudo()
        quando, _motivo = pedido._gz_lembrete_previsto(momento, agora)
        if not quando or quando > agora:
            return False
        if momento == "conferencia_atrasada":
            pedido._gz_avisar("conferencia_atrasada")
            return True
        contador = "assinatura_lembretes" if momento == "assinar_lembrete" else "docs_lembretes"
        numero = pedido[contador] + 1
        pedido.write({contador: numero})
        pedido._gz_avisar(momento, chave="%s:%d" % (momento, numero))
        return True

    # ── Encerrar o pedido sem assinatura (M1) ───────────────────────────
    @api.model
    def _cron_encerrar_sem_assinatura(self, limite=100):
        """Rotina "Autoatendimento: encerrar pedido sem assinatura", a cada hora (M1).

        Por unidade (os dias são dela; 0 desliga), no máximo `limite` pedidos por rodada, cada um
        isolado por savepoint e, dentro da rotina, com commit a cada um. Devolve quantos
        encerrou."""
        agora = fields.Datetime.now()
        feitos = 0
        na_rotina = bool(self.env.context.get("cron_id"))
        unidades = self.sudo()._read_group(
            [("estado", "in", ABERTOS), ("company_id", "!=", False)], ["company_id"])
        for (empresa,) in unidades:
            dias = empresa.sudo().gz_adesao_encerrar_dias
            if dias <= 0 or feitos >= limite:
                continue
            for pedido in self._gz_sem_assinatura(empresa, agora - timedelta(days=dias),
                                                  limite - feitos):
                try:
                    with self.env.cr.savepoint():
                        pedido._gz_encerrar_sem_assinatura(dias)
                        feitos += 1
                except Exception:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception("GZ autoatendimento: %s (sem assinatura) não foi encerrado",
                                      pedido.name)
                if na_rotina:
                    self.env["ir.cron"]._commit_progress(1)
        return feitos

    @api.model
    def _gz_sem_assinatura(self, empresa, corte, teto):
        """Os pedidos ABERTOS da unidade parados sem assinatura desde antes de `corte`: a assinar
        (também o caso misto e o termo novo) ou com o termo recusado/vencido, sem envio, alteração
        nem reenvio do termo depois de `corte` — nem o pedido pela pessoa na página
        (`reenvio_assinatura_em`), nem o "assinar" mandado pela equipe (aba dos parados, tela de
        Assinaturas). Os lembretes automáticos não contam."""
        a_assinar = ["|",
                     ("termo_ids", "any", [("estado", "not in", TERMO_SEM_ASSINAR)]),
                     ("contrato_id", "any", [("estado", "not in", TERMO_SEM_ASSINAR)])]
        dominio = [("company_id", "=", empresa.id), ("estado", "in", ABERTOS),
                   ("enviada_em", "!=", False), ("enviada_em", "<", corte),
                   "|", ("alterada_em", "=", False), ("alterada_em", "<", corte),
                   "|", ("reenvio_assinatura_em", "=", False), ("reenvio_assinatura_em", "<", corte),
                   ("envio_ids", "not any", [("momento", "in", ("recebido", "assinar")),
                                             ("create_date", ">=", corte)]),
                   "|", ("termo_alerta", "!=", False)] + a_assinar \
            + list(self._gz_dominio_sem_assinatura_extra())
        return self.sudo().with_company(empresa).search(dominio, order="enviada_em, id", limit=teto)

    @api.model
    def _gz_dominio_sem_assinatura_extra(self):
        """FR3 (gancho da Gestão de Contratos; CT1 do parecer 05): o que mais tira um pedido do
        encerramento automático — a área tira quem já assinou e espera só a reassinatura de uma
        correção (o termo assinado vale até o novo; o pedido não cai em 30 dias). Padrão: nada."""
        return []

    def _gz_encerrar_sem_assinatura(self, dias):
        """Encerra pelo caminho de sempre (`_gz_encerrar` com o momento "cancelado": termos
        cancelados, vínculos que aguardavam desligados, cadastro do pedido arquivado — decisão
        6) e avisa o associado pela fila com o motivo "o prazo terminou; refaça quando quiser"
        (com a página do convênio). A mensagem leva `CONTEXTO_AUTOMATICO`: se não chegar, ninguém
        precisa ligar. O lead do CRM fica perdido por "não assinou o termo"."""
        self.ensure_one()
        pedido = self.sudo()
        # 1710c (FC5, R5/N10 da reauditoria c1): par de pedidos abertos do MESMO CPF (de antes da
        # regra "um pedido aberto por CPF"): o mais antigo se encerra calado — mandar "refaça
        # quando quiser" a quem já segue noutro pedido confunde a família. Só a nota no histórico.
        outro = pedido._gz_outros_do_cpf(ABERTOS)[:1]
        if outro:
            motivo = self.env._(
                "o prazo para assinar o termo terminou (%(d)s dias sem assinatura), e o mesmo CPF "
                "segue no pedido %(o)s. A família não foi avisada deste encerramento.",
                d=dias, o=outro.name)
            pedido.with_context(gz_crm_perda="assinatura")._gz_encerrar(
                motivo, momento="cancelado", avisar=False)
            return True
        motivo = self.env._(
            "o prazo para assinar o termo terminou (%(d)s dias sem assinatura). Quando quiser, é só "
            "refazer o pedido pela página %(p)s", d=dias, p=pedido._gz_pagina_publica())
        pedido.with_context(gz_crm_perda="assinatura")._gz_encerrar(
            motivo, momento="cancelado", avisar=False)
        # A mensagem é de um fato automático: espera a janela da unidade (N2, `_usa_janela`).
        pedido._gz_avisar("cancelado", contexto={"motivo": motivo, CONTEXTO_AUTOMATICO: True})
        return True

    def _gz_pagina_publica(self):
        """A página pública do autoatendimento do convênio do pedido (sem token: é só o endereço
        para refazer o pedido): `/adesao/<atalho>` ou `/adesao`."""
        self.ensure_one()
        convenio = self.sudo().titular_vinculo_id.convenio_id or self.sudo().convenio_id
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        atalho = convenio.gz_adesao_slug if convenio else ""
        return "%s/adesao%s" % (base, "/" + atalho if atalho else "")

    # ── Resumo diário aos responsáveis ──────────────────────────────────
    @api.model
    def _cron_resumo_diario(self):
        """Rotina "Autoatendimento: resumo diário aos responsáveis", a cada hora.

        Varre as unidades (poucas por natureza: `CRONS_SEM_TETO_JUSTIFICADOS`); as listas de cada
        uma têm teto. Cada unidade isolada por savepoint."""
        agora = fields.Datetime.now()
        feitos = 0
        unidades = self.env["res.company"].sudo().search([("gz_adesao_resumo_ativo", "=", True)])
        for empresa in unidades:
            try:
                with self.env.cr.savepoint():
                    if self._gz_resumo_diario_enviar(empresa, agora):
                        feitos += 1
            except Exception:  # noqa: BLE001 — isolado pelo savepoint
                _logger.exception("GZ autoatendimento: o resumo diário de %s falhou",
                                  empresa.name)
        return feitos

    @api.model
    def _gz_resumo_local(self, empresa, agora):
        """`agora` (UTC sem fuso) na hora local da unidade."""
        return pytz.utc.localize(agora).astimezone(empresa._gz_fuso())

    @api.model
    def _gz_resumo_diario_enviar(self, empresa, agora):
        """O resumo de hoje desta unidade, se é dia útil, já passou da hora local e ainda não
        saiu hoje. Lista vazia: o dia fica conferido e nada sai. Devolve True quando enviou."""
        empresa = empresa.sudo()
        local = self._gz_resumo_local(empresa, agora)
        hoje = local.date()
        hora = local.hour + local.minute / 60.0 + local.second / 3600.0
        # Q9 (11/11/2026): dia útil com os feriados nacionais (gz_base) — no feriado o resumo não sai;
        # sai no dia útil seguinte, com o que estiver pendente
        if not dias_uteis.dia_util(hoje) or hora < (empresa.gz_adesao_resumo_hora or 0.0):
            return False
        if empresa.gz_adesao_resumo_em and empresa.gz_adesao_resumo_em >= hoje:
            return False
        dados = self._gz_resumo_diario_dados(empresa, agora)
        empresa.gz_adesao_resumo_em = hoje
        if not dados["total"]:
            return False
        self._gz_resumo_diario_email(empresa, dados)
        texto = self._gz_resumo_diario_texto(dados)
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        for usuario in empresa._gz_adesao_responsaveis():
            if usuario.partner_id.phone:
                Envio._gz_enfileirar(empresa, "resp_resumo", "resumo:%s" % hoje.isoformat(),
                                     destinatario="responsavel", user=usuario,
                                     contexto={"texto": texto})
        return True

    @api.model
    def _gz_resumo_optout_desde(self, empresa, agora):
        """Desde quando o resumo mostra os opt-outs: o último resumo (na hora dele) ou 24 h —
        o que vier antes. Na segunda-feira, cobre o fim de semana."""
        desde = agora - timedelta(hours=RESUMO_OPTOUT_HORAS)
        if empresa.gz_adesao_resumo_em:
            minutos = int(round((empresa.gz_adesao_resumo_hora or 0.0) * 60))
            minutos = min(max(minutos, 0), 23 * 60 + 59)
            fuso = empresa._gz_fuso()
            ultimo = fuso.localize(datetime.combine(
                empresa.gz_adesao_resumo_em, time(minutos // 60, minutos % 60)))
            desde = min(desde, ultimo.astimezone(pytz.utc).replace(tzinfo=None))
        return desde

    @api.model
    def _gz_resumo_diario_dados(self, empresa, agora=None):
        """As listas do resumo desta unidade (só as que têm pedido):
        {"unidade", "data", "link", "total", "secoes": [{"chave", "titulo", "curto", "ajuda",
        "cor", "antigo", "itens": [{"pedido", "tipo", "titular", "convenio", "detalhe", "link"}],
        "total", "mais"}]}. Sem CPF, telefone ou dado de saúde."""
        agora = agora or fields.Datetime.now()
        empresa = empresa.sudo()
        Adesao = self.sudo().with_company(empresa)
        unidade = [("company_id", "=", empresa.id)]
        sem_alerta = [("termo_alerta", "=", False)]
        dias = max(empresa.gz_adesao_parado_dias or 0, 0)
        encerrar = max(empresa.gz_adesao_encerrar_dias or 0, 0)
        alertas = dict(self._fields["termo_alerta"].selection)
        env = self.env

        def idade(desde):
            return self._gz_resumo_idade(desde, agora)

        def hora(pedido, momento_utc):
            return pedido._gz_hora_local(momento_utc) if momento_utc else "—"

        def enviado(pedido):
            return pedido.primeiro_envio_em or pedido.enviada_em

        def falha(pedido):
            envio = pedido.envio_ids.filtered(lambda e: e.estado == "falhou")[:1]
            if not envio:
                return env._("WhatsApp não entregue: ligue para a família.")
            return env._("WhatsApp não entregue (%(m)s): %(e)s", m=envio._gz_rotulo(),
                         e=envio.erro or "—")

        # (chave, título, rótulo curto do WhatsApp, ajuda, cor, domínio, ordem, desde quando
        #  — o "mais antigo" —, detalhe de cada linha)
        listas = [
            ("atrasados", env._("Atrasados"), env._("Atrasados"),
             env._("Passaram do prazo de conferência. Aparecem todo dia até a aprovação ou o "
                   "encerramento."), "#c0392b",
             [("estado", "=", "pendente"), ("atrasada", "=", True)] + sem_alerta, "prazo_em, id",
             lambda p: p.enviada_em,
             lambda p: env._("prazo era %(p)s; na conferência %(i)s", p=hora(p, p.prazo_em),
                             i=idade(p.enviada_em))),
            ("aprovar", env._("Para aprovar"), env._("Para aprovar"),
             env._("Na conferência da equipe, dentro do prazo."), "#1f8a93",
             [("estado", "=", "pendente"), ("atrasada", "=", False)] + sem_alerta,
             "enviada_em, id", lambda p: p.enviada_em,
             lambda p: env._("na conferência %s", idade(p.enviada_em))),
            ("termo", env._("Termo recusado ou vencido"), env._("Termo recusado ou vencido"),
             env._("Gere um termo novo ou encerre o pedido."), "#c0392b",
             [("estado", "in", ABERTOS), ("termo_alerta", "!=", False)], "id", None,
             lambda p: alertas.get(p.termo_alerta, "")),
            ("parado", env._("Termo sem assinatura há %s dia(s) ou mais", dias),
             env._("Termo sem assinatura há %s+ dia(s)", dias),
             env._("Ligue para a família, reenvie o termo ou encerre o pedido.") + " " + (
                 env._("Sem assinatura em %s dias, o pedido se encerra sozinho.", encerrar)
                 if encerrar > 0 else env._("Nada é cancelado sozinho.")), "#f28c28",
             [("estado", "=", "aguardando_assinatura")] + sem_alerta
             + self._gz_dominio_enviado_ate(agora - timedelta(days=dias)),
             "primeiro_envio_em, enviada_em, id", enviado,
             lambda p: env._("termo enviado em %(d)s, %(i)s", d=hora(p, enviado(p)),
                             i=idade(enviado(p)))),
            ("falhou", env._("Aviso não entregue: ligar para a família"),
             env._("Aviso não entregue (ligar)"),
             env._("Uma mensagem ao associado não saiu. Depois de falar com a família, use \"Já "
                   "falei com a família\" no pedido."), "#c0392b",
             [("aviso_falhou", "=", True), ("estado", "!=", "cancelada")], "id", None, falha),
            ("optout", env._("Pediu para sair do WhatsApp"), env._("Pediu para sair do WhatsApp"),
             env._("O celular do pedido respondeu SAIR/PARAR: a divulgação parou, as mensagens "
                   "do pedido continuam. Confirme com a família."), "#6e6e73",
             [("optout_em", ">=", self._gz_resumo_optout_desde(empresa, agora))],
             "optout_em desc, id", None,
             lambda p: env._("pediu para sair em %s", hora(p, p.optout_em))),
        ]
        secoes = []
        for chave, titulo, curto, ajuda, cor, dominio, ordem, desde, detalhe in listas:
            if chave == "parado" and dias <= 0:
                continue        # 0 dias = o aviso de termo parado está desligado (B2)
            pedidos = Adesao.search(unidade + dominio, order=ordem, limit=RESUMO_ITENS_MAX)
            if not pedidos:
                continue
            total = len(pedidos)
            if total >= RESUMO_ITENS_MAX:
                total = Adesao.search_count(unidade + dominio)
            secoes.append({
                "chave": chave, "titulo": titulo, "curto": curto, "ajuda": ajuda, "cor": cor,
                "antigo": idade(desde(pedidos[0])) if desde else "",
                "itens": [pedido._gz_resumo_item(detalhe(pedido)) for pedido in pedidos],
                "total": total, "mais": total - len(pedidos),
            })
        gestor = self.env["gz.clinica.registro.gestor"]._gz_resumo_secao_vencidos(
            empresa, self._gz_resumo_local(empresa, agora).date(), idade, limite=RESUMO_ITENS_MAX)
        if gestor:
            secoes.append(gestor)
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return {
            "unidade": empresa._gz_adesao_nome_unidade(),
            "data": self._gz_resumo_local(empresa, agora).strftime("%d/%m/%Y"),
            "link": "%s/odoo/clinica-autoatendimento" % base,
            "total": sum(secao["total"] for secao in secoes),
            "secoes": secoes,
        }

    @api.model
    def _gz_resumo_idade(self, desde, agora):
        """"há 40 min", "há 5 h", "há 1 dia", "há 3 dias"."""
        if not desde:
            return ""
        minutos = max(int((agora - desde).total_seconds() // 60), 0)
        if minutos < 60:
            return self.env._("há %s min", minutos)
        if minutos < 24 * 60:
            return self.env._("há %s h", minutos // 60)
        dias = minutos // (24 * 60)
        return self.env._("há 1 dia") if dias == 1 else self.env._("há %s dias", dias)

    def _gz_resumo_item(self, detalhe):
        """Uma linha do resumo: número, tipo, titular, convênio, o porquê e o link do pedido."""
        self.ensure_one()
        registro = self.sudo()
        convenio = registro.convenio_id or registro.titular_vinculo_id.convenio_id
        return {
            "pedido": registro.name or "",
            "tipo": self.env._("Pré-cadastro") if registro.tipo == "cadastro"
            else self.env._("Pedido de inclusão"),
            "titular": registro.t_nome or registro.titular_id.name or "",
            "convenio": convenio.display_name if convenio else "",
            "detalhe": detalhe or "",
            "link": registro._gz_link(),
        }

    @api.model
    def _gz_resumo_diario_email(self, empresa, dados):
        """O e-mail do resumo (template editável, layout interno) aos responsáveis com e-mail."""
        template = self.env.ref("gz_clinica_adesao.mail_template_resumo_diario",
                                raise_if_not_found=False)
        parceiros = empresa._gz_adesao_responsaveis().partner_id.filtered("email")
        if not template or not parceiros:
            return False
        valores = {"recipient_ids": [(6, 0, parceiros.ids)],
                   "email_from": empresa.email_formatted
                   or self.env["ir.mail_server"].sudo()._get_default_from_address()}
        # `with_company`: o rodapé do layout mostra a UNIDADE (e não a empresa ativa da rotina).
        template.sudo().with_company(empresa).with_context(gz_resumo=dados).send_mail(
            empresa.id, force_send=False, email_values=valores)
        return True

    @api.model
    def _gz_resumo_diario_texto(self, dados):
        """O WhatsApp curto do resumo (só contagens; os nomes ficam no e-mail e no Odoo). A fila
        acrescenta o link da lista."""
        linhas = [self.env._("Resumo do autoatendimento — %(u)s, %(d)s:",
                             u=dados["unidade"], d=dados["data"][:5])]
        for secao in dados["secoes"]:
            linha = "• %s: %s" % (secao["curto"], secao["total"])
            if secao["antigo"]:
                linha += " " + (self.env._("(o mais antigo %s)", secao["antigo"])
                                if secao["total"] > 1 else "(%s)" % secao["antigo"])
            linhas.append(linha)
        linhas.append(self.env._("Detalhes no e-mail e no Odoo:"))
        return "\n".join(linhas)

    # ── Opt-out em processo (D4') ───────────────────────────────────────
    @api.model
    def _gz_optout_em_processo(self, phone, source=""):
        """O número `phone` acabou de pedir para sair (gancho do Whats MKT). Os pedidos ABERTOS
        cujas mensagens vão para ele são marcados e a equipe da unidade de cada um é avisada.
        Devolve esses pedidos."""
        alvo = chave_celular(self.env["wl.lead"].normalize_phone(phone) or phone)
        if len(alvo) < 8:
            return self.browse()
        candidatos = self.sudo().search(
            [("estado", "in", ABERTOS), "|", ("celular", "ilike", alvo[-4:]),
             ("titular_id.phone", "ilike", alvo[-4:])], order="id", limit=50)
        pedidos = candidatos.filtered(lambda p: chave_celular(p._gz_destino_whatsapp()) == alvo)
        for pedido in pedidos:
            try:
                with self.env.cr.savepoint():
                    pedido._gz_avisar_optout(alvo, source)
            except Exception:  # noqa: BLE001 — isolado pelo savepoint; o opt-out já valeu
                _logger.exception("GZ autoatendimento: o aviso de opt-out de %s falhou",
                                  pedido.name)
        return pedidos

    def _gz_avisar_optout(self, alvo, source=""):
        """`optout_em`, nota com notificação aos responsáveis e uma atividade a cada um."""
        self.ensure_one()
        pedido = self.sudo()
        empresa = pedido._gz_empresa()
        responsaveis = empresa._gz_adesao_responsaveis()
        pedido.optout_em = fields.Datetime.now()
        resumo = self.env._("O número pediu para sair: as mensagens do pedido continuam; confirme "
                            "com a família")
        corpo = self.env._(
            "O celular do pedido (final %(f)s) pediu para sair das mensagens de divulgação "
            "(%(o)s). As mensagens deste pedido continuam chegando: confirme com a família se o "
            "pedido segue.", f=alvo[-4:], o=source or self.env._("WhatsApp"))
        pedido.message_post(body=corpo, subject=self.env._("Pediu para sair do WhatsApp"),
                            message_type="notification", subtype_xmlid="mail.mt_comment",
                            partner_ids=responsaveis.partner_id.ids,
                            author_id=self.env.ref("base.partner_root").id)
        tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
        for usuario in responsaveis:
            if pedido.activity_ids.filtered(
                    lambda a, u=usuario: a.user_id == u and a.summary == resumo):
                continue
            pedido.activity_schedule(
                activity_type_id=tipo.id if tipo else False, summary=resumo,
                note=html_escape(corpo), user_id=usuario.id, date_deadline=empresa._gz_hoje())
        return True
