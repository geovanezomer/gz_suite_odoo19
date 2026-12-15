# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Rate limiter global de mensagens WhatsApp.
#
# Motivo de existir: o parâmetro wl.max_per_hour é um teto de PROTEÇÃO
# contra bloqueio do número pelo WhatsApp — mas ele só contava mensagens
# de wl.campaign.recipient. Módulos-cliente como gz_clinica_whatsapp e
# gz_automation enviam DIRETO pelo provider (send_text), sem passar por
# campaign.recipient. Resultado: o Whats MKT pensava que enviou 150/h
# quando o número mandou 250/h (150 campanha + 100 lembretes).
#
# ── POR QUE A CONTAGEM SAIU DA MEMÓRIA ───────────────────────────────
#
# A versão anterior guardava os envios de clientes num dict de módulo
# (`_CLIENT_SENDS`) protegido por `threading.Lock`, com o comentário
# "usa Lock para não perder contagem em concorrência de workers".
#
# O comentário estava errado, e o erro era caro. `threading.Lock`
# serializa THREADS DENTRO DE UM PROCESSO. Os workers do Odoo são
# PROCESSOS separados (`--workers=N`), cada um com seu próprio espaço de
# memória — portanto cada um com seu próprio `_CLIENT_SENDS`, começando
# do zero e sem enxergar os demais.
#
# Com 4 workers, o teto de 200/h autorizava até 800 envios/h. E o teto
# existe justamente para evitar o bloqueio do número pelo WhatsApp: um
# limitador que erra para cima não é um limitador, é uma falsa sensação
# de proteção. Nenhum teste pegaria isso — ambiente de teste roda num
# processo só.
#
# A contagem agora vive em `wl.send.log`, uma tabela. O custo é um INSERT
# por lote de envio, desprezível diante da chamada HTTP ao provider que
# vem logo em seguida.
#
# ── POR QUE EXISTE consume_budget() ──────────────────────────────────
#
# Persistir resolve a contagem, não a corrida. `remaining_budget()` é um
# check-then-act clássico: dois workers perguntam ao mesmo tempo, ambos
# ouvem "cabem 5", ambos mandam 5, saem 10.
#
# `consume_budget()` fecha isso com `pg_advisory_xact_lock`: um lock do
# PostgreSQL, portanto entre PROCESSOS, liberado ao fim da transação.
# Consultar e reservar acontecem dentro dele, então dois workers nunca
# leem o mesmo saldo.
#
# `remaining_budget()` continua existindo e é útil para decidir se vale
# começar um ciclo — mas quem envia de verdade deve usar
# `consume_budget()`.
#
# ── POR QUE NADA DAQUI ACEITA RPC (onda a4, 16/10/2026) ──────────────
#
# Todo método público do limitador é `@api.private`. O `call_kw` do
# Odoo 19 só barra método privado e não confere permissão nenhuma num
# AbstractModel; e `_registrar` grava em `sudo`. Abertos, qualquer
# usuário — até portal — esgotava o teto da hora com
# `consume_budget(count=10000)` (nenhum lembrete, código ou cobrança
# saía) ou o furava com `release_budget(count=10000)` (linha negativa
# na janela). Quem usa são os módulos em Python (campanha,
# `send_text_safe`, lembretes da clínica, cobrança, acesso do paciente).

import logging
import time
from datetime import timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

# Chave do advisory lock. Constante arbitrária, só precisa ser estável e
# não colidir com outro uso de advisory lock na mesma base. Advisory
# locks do PostgreSQL são por banco, então o escopo já é o correto.
_LOCK_KEY = 8071142003

#: Quanto o envio AVULSO espera a trava do teto (pacote 0811n, BUG-04): segundos, e a cada quanto
#: tenta de novo. O lote da clínica ou de uma campanha segura a trava enquanto envia; o código
#: pedido no balcão não pode esperar o lote inteiro (~1 min).
ESPERA_TRAVA_AVULSO = 3.0
ESPERA_TRAVA_PASSO = 0.2


class WlSendLog(models.Model):
    """Registro de envios para a janela deslizante do limitador.

    Não é histórico de mensagens — para isso existem
    `wl.campaign.recipient` e `gz.whatsapp.message`. Aqui só interessa
    "quantas saíram e quando", para o teto por hora.

    Uma linha por LOTE, com `count`, e não uma linha por mensagem: um
    disparo de 150 grava uma linha, não 150.
    """

    _name = "wl.send.log"
    _description = "Envios de WhatsApp para o teto por hora"
    _order = "sent_at desc"
    _rec_name = "sent_at"

    sent_at = fields.Datetime(
        "Enviado em", required=True, index=True,
        default=lambda self: fields.Datetime.now(),
    )
    count = fields.Integer("Mensagens", required=True, default=1)
    source = fields.Char(
        "Origem", index=True,
        help="Módulo ou fluxo que enviou. Serve para responder 'quem "
             "consumiu o teto' quando um disparo for barrado.",
    )
    company_id = fields.Many2one(
        "res.company", string="Empresa",
        default=lambda self: self.env.company,
        help="Registrado para diagnóstico. O teto continua GLOBAL por "
             "base — o limite é do número do WhatsApp, não da empresa. "
             "Se um dia houver uma instância Evolution por empresa, este "
             "campo é por onde a segregação entra.",
    )

    @api.model
    def _gc_send_log(self, dias=7):
        """Remove registros velhos.

        A janela do limitador é de 1 hora; sete dias existem para o
        painel poder responder "quanto saiu ontem". Mesmo no teto, são
        poucos milhares de linhas.
        """
        limite = fields.Datetime.now() - timedelta(days=dias)
        antigos = self.sudo().search([("sent_at", "<", limite)])
        quantos = len(antigos)
        antigos.unlink()
        if quantos:
            _logger.info("wl.send.log: %s registro(s) antigo(s) removido(s).",
                         quantos)
        return quantos


class WlRateLimiter(models.AbstractModel):
    _name = "wl.rate.limiter"
    _description = "Rate limiter global de mensagens WhatsApp"

    # ── Configuração ─────────────────────────────────────────────────

    @api.private
    @api.model
    def max_per_hour(self):
        """Teto global configurado. 0 = sem teto."""
        return int(
            self.env["ir.config_parameter"].sudo().get_param(
                "wl.max_per_hour", 200)
        )

    # ── Leitura ──────────────────────────────────────────────────────

    @api.private
    @api.model
    def sent_last_hour(self):
        """Mensagens enviadas nos últimos 60 minutos.

        **Fonte única: `wl.send.log`.** Antes eram duas — campanhas
        contadas por `search_count` em `wl.campaign.recipient`, clientes
        por um contador em memória — e duas fontes impediam a reserva
        atômica de cobrir o maior emissor.

        Não dava para reservar campanha sob o advisory lock mantendo a
        contagem por `recipient`: ou o lock ficaria segurado durante os
        envios HTTP (com `wl.send_delay_seconds` entre cada, minutos
        travando todo o resto), ou a contagem só apareceria no commit,
        depois de o saldo já ter sido lido por outro worker.

        Com fonte única, quem envia reserva antes e devolve o que não
        saiu. Consequência da mudança: no primeiro deploy, as campanhas
        enviadas na hora anterior deixam de ser contadas — uma janela de
        até 60 minutos em que o teto fica mais folgado. Aceito uma vez,
        contra um limitador que errava para cima todo dia.
        """
        uma_hora_atras = fields.Datetime.now() - timedelta(hours=1)
        return self._clientes_na_janela(uma_hora_atras)

    @api.private
    @api.model
    def remaining_budget(self):
        """Quantas mensagens ainda cabem na hora corrida.

        Retorna ``None`` quando não há teto configurado, ou um int >= 0.

        **Isto é uma consulta, não uma reserva.** Entre a resposta e o
        envio, outro worker pode consumir o mesmo saldo. Use para decidir
        se vale iniciar um ciclo; para enviar, use `consume_budget`.
        """
        limite = self.max_per_hour()
        if not limite:
            return None
        return max(limite - self.sent_last_hour(), 0)

    # ── Reserva atômica ──────────────────────────────────────────────

    @api.private
    @api.model
    def lote_em_andamento(self, source=None):
        """True se outro lote está enviando agora (26/09/2026).

        Para rotinas que enviam VÁRIAS mensagens na mesma transação: em vez
        de esperar a trava (e arriscar estourar o tempo da rotina), pulam o
        ciclo. Se a trava estiver livre, quem pergunta FICA com ela até o
        fim da própria transação — é o que se quer, já que vai enviar."""
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s)", (_LOCK_KEY,))
        livre = self.env.cr.fetchone()[0]
        if not livre:
            _logger.info("wl.rate.limiter: outro lote em andamento — '%s' "
                         "fica para o próximo ciclo.", source or "?")
        return not livre

    @api.private
    @api.model
    def consume_budget(self, count=1, source=None, esperar=True, espera_max=None):
        """Reserva atomicamente até ``count`` mensagens do teto.

        Devolve quantas foram AUTORIZADAS — pode ser menos que o pedido,
        e pode ser zero. Envie exatamente essa quantidade.

        A reserva acontece sob `pg_advisory_xact_lock`, que serializa
        entre processos e é liberado no fim da transação. Dois workers
        nunca leem o mesmo saldo.

        **A reserva é otimista quanto ao envio**: conta antes de mandar.
        Se o provider falhar depois, o teto ficou consumido a mais —
        erra para menos capacidade, nunca para mais mensagens, que é o
        lado certo de errar quando a consequência é o bloqueio do
        número. Para devolver o que não saiu, chame `release_budget`.

        Uso típico::

            autorizadas = limitador.consume_budget(len(fila), source="lembretes")
            for msg in fila[:autorizadas]:
                enviar(msg)

        ``espera_max`` (segundos; pacote 0811n, BUG-04): com teto, espera a
        trava no máximo isso e devolve None se outro lote continua com ela —
        para o envio avulso, que não pode ficar preso atrás de um lote. Sem
        ele, espera o quanto for (o comportamento de sempre de
        ``esperar=True``).
        """
        if count <= 0:
            return 0
        # LOTES: `esperar=False` (26/09/2026). A trava é liberada só no FIM
        # da transação, e o lote envia tudo — com as pausas — dentro dela.
        # Esperando, o segundo lote (campanha x clínica) aguardava o
        # primeiro inteiro (~80 s) e ainda enviava o seu: a soma passava do
        # tempo máximo de uma rotina, o Odoo a interrompia e DESFAZIA a
        # transação — as mensagens já tinham saído, a marca de "enviada"
        # voltava, e o próximo ciclo mandava DE NOVO. Tentando, quem chega
        # com outro lote em andamento recebe None e fica para o próximo
        # ciclo. A trava vale mesmo sem teto: é também o que impede dois
        # lotes de intercalar mensagens abaixo do intervalo configurado.
        if not esperar:
            self.env.cr.execute(
                "SELECT pg_try_advisory_xact_lock(%s)", (_LOCK_KEY,))
            if not self.env.cr.fetchone()[0]:
                _logger.info(
                    "wl.rate.limiter: outro lote em andamento — '%s' fica "
                    "para o próximo ciclo.", source or "?")
                return None
        limite = self.max_per_hour()
        if not limite:
            self._registrar(count, source)
            return count

        # Lock de transação: liberado no commit ou rollback, sem risco de
        # ficar preso se algo estourar no meio. (Reentrante: quem já tem a
        # trava pelo `esperar=False` passa direto.)
        if esperar and espera_max is not None:
            # Tenta em vez de esperar: `pg_try_` não fica na fila da trava,
            # e o `lock_timeout` do Postgres abortaria a transação de quem
            # chamou (o pedido do código inteiro).
            limite_espera = time.monotonic() + max(espera_max, 0)
            while True:
                self.env.cr.execute(
                    "SELECT pg_try_advisory_xact_lock(%s)", (_LOCK_KEY,))
                if self.env.cr.fetchone()[0]:
                    break
                if time.monotonic() >= limite_espera:
                    _logger.info(
                        "wl.rate.limiter: outro lote segura a trava há mais de "
                        "%s s — '%s' fica para depois.", espera_max, source or "?")
                    return None
                time.sleep(ESPERA_TRAVA_PASSO)
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        disponivel = max(limite - self.sent_last_hour(), 0)
        autorizadas = min(count, disponivel)
        if autorizadas:
            self._registrar(autorizadas, source)
        else:
            _logger.info(
                "wl.rate.limiter: teto de %s/h atingido, %s mensagem(ns) de "
                "'%s' adiada(s).", limite, count, source or "?")
        return autorizadas

    @api.private
    @api.model
    def release_budget(self, count=1, source=None):
        """Devolve ao teto mensagens reservadas que não foram enviadas.

        Grava uma linha com ``count`` negativo em vez de apagar a
        reserva: a soma da janela fica correta e o registro do que foi
        tentado permanece, o que importa quando se investiga por que um
        disparo foi barrado.
        """
        if count <= 0:
            return
        self._registrar(-count, source and ("%s:devolvido" % source))

    # ── Compatibilidade ──────────────────────────────────────────────

    @api.private
    @api.model
    def record_sent(self, count=1, source=None):
        """Cliente informa que acabou de enviar N mensagens.

        Mantido para os chamadores existentes (`gz_automation`,
        `gz_clinica_whatsapp`). Continua correto: registra o que já saiu.

        O que ele NÃO faz é reservar — quem chama isto depois de enviar
        já correu o risco de dois workers passarem pelo mesmo saldo.
        Preferir `consume_budget` antes do envio.

        Chame só quando o envio foi de fato bem-sucedido.
        """
        if count <= 0:
            return
        self._registrar(count, source)

    # ── Internos ─────────────────────────────────────────────────────

    @api.model
    def _registrar(self, count, source=None):
        self.env["wl.send.log"].sudo().create({
            "sent_at": fields.Datetime.now(),
            "count": count,
            "source": (source or "")[:64] or False,
        })

    @api.model
    def _clientes_na_janela(self, desde):
        """Soma de ``count`` no `wl.send.log` a partir de ``desde``.

        SQL direto em vez de `read_group` porque isto roda dentro do
        advisory lock, no caminho crítico de todo envio: quanto menos
        camada, menos tempo com o lock segurado. Parametrizado.

        O `flush_model` é obrigatório: o `create` do `_registrar` pode
        estar só no cache do ORM, e o SQL cru não o enxergaria.
        """
        self.env["wl.send.log"].flush_model(["sent_at", "count"])
        self.env.cr.execute(
            "SELECT COALESCE(SUM(count), 0) FROM wl_send_log "
            "WHERE sent_at >= %s", (desde,))
        return int(self.env.cr.fetchone()[0] or 0)
