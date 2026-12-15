# -*- coding: utf-8 -*-
"""Tempo de espera, alerta e prioridade clínica na fila.

**O achado**, da varredura de 30/08/2026: `gz.clinica.fila` grava
`hora_entrada_fila` e `hora_chamada`, e a diferença entre os dois nunca
era calculada. Grep de `tempo_espera` voltava vazio no módulo inteiro.

A sala de espera é o setor onde o tempo É o serviço, e o sistema não
sabia responder quanto alguém está esperando agora, nem qual foi a
média do dia. Os dois carimbos estavam gravados; faltava o campo que os
subtrai.

**E a prioridade clínica não chegava à fila.** A triagem detecta PA
190/120 e escreve o alerta; a ordem era `is_preferencial desc,
data_hora asc` — que cobre gestante, idoso e PCD, não risco clínico.
Quem chegava com sinais alterados esperava igual a quem veio para
rotina.

Os limiares vieram de pesquisa, não de palpite: pacientes consideram
aceitável esperar de 15 a 30 minutos após o horário marcado, e além
disso começa a sensação de desorganização. O amarelo em 20 minutos dá à
recepção tempo de agir ANTES de cruzar esse limite.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class ResCompany(models.Model):
    _inherit = "res.company"

    #: Limiares de espera, em minutos.
    #:
    #: Padrões de 20 e 40 vindos de pesquisa de satisfação: 15 a 30
    #: minutos é a faixa aceitável, e o PL 5088/19 propõe 30 como
    #: máximo. O amarelo antes do limite serve para agir, não para
    #: constatar.
    gz_espera_alerta_min = fields.Integer(
        string="Espera: alerta (min)", default=20,
        help="Acima disto a linha da fila fica amarela. O padrão de 20 "
             "vem da faixa que os pacientes consideram aceitável "
             "(15 a 30 min) — avisar antes do limite dá tempo de agir.")
    gz_espera_critico_min = fields.Integer(
        string="Espera: crítico (min)", default=40,
        help="Acima disto a linha fica vermelha. Passou bem do que a "
             "pesquisa aponta como aceitável.")
    gz_painel_por_consultorio = fields.Integer(
        string="Nomes por consultório no painel", default=6,
        help="Quantos pacientes aparecem na TV por especialidade. Seis "
             "é suficiente pelo intervalo entre atendimentos — mais que "
             "isso e o nome de quem acabou de chegar some antes de ser "
             "lido.")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gz_espera_alerta_min = fields.Integer(
        related="company_id.gz_espera_alerta_min", readonly=False)
    gz_espera_critico_min = fields.Integer(
        related="company_id.gz_espera_critico_min", readonly=False)
    gz_painel_por_consultorio = fields.Integer(
        related="company_id.gz_painel_por_consultorio", readonly=False)


class FilaAtendimento(models.Model):
    _inherit = "gz.clinica.fila"

    #: A ordem considera PREFERÊNCIA LEGAL, e só ela.
    #:
    #: **Corrigido em 30/08/2026, na mesma sessão.** A primeira versão
    #: deste arquivo dava peso ao alerta clínico e reordenava por risco.
    #: Estava errado, e a correção veio de quem opera:
    #:
    #: > "Reordena se é idoso, gestante, PCD. Não atendemos urgências e
    #: > emergências, mas respeitamos prioridades. As classificações e
    #: > riscos ficam no prontuário da triagem e aparecem na consulta."
    #:
    #: A distinção importa. Reordenar por risco clínico é protocolo de
    #: pronto-socorro, e prometeria um atendimento que esta clínica não
    #: presta — o paciente com PA 190/120 precisa de emergência, não de
    #: subir na fila da consulta eletiva.
    #:
    #: O alerta continua VISÍVEL na fila e na consulta. Sinalizar é
    #: informar quem atende; reordenar seria assumir um papel que a
    #: clínica não tem.
    #:
    #: `_order` no modelo, e não no controller: a regra estava escondida
    #: em `_buscar_fila` do painel, e qualquer outra tela que listasse a
    #: fila usaria ordem diferente.
    _order = ("prioridade desc, hora_entrada_fila asc")

    #: Espera em ANDAMENTO — não armazenado, muda a cada segundo.
    tempo_espera_min = fields.Integer(
        string="Esperando há (min)", compute="_compute_espera_corrente",
        help="Minutos desde a entrada na fila. Para de contar quando o "
             "paciente é chamado.")
    #: Espera CONCLUÍDA — armazenado, é o que permite relatório.
    #:
    #: Dois campos e não um: o primeiro responde "quem está esperando
    #: demais agora"; o segundo, "qual foi a espera média em julho". Um
    #: campo só não faz as duas coisas — não armazenado não agrega,
    #: armazenado não acompanha o relógio.
    tempo_esperado_min = fields.Integer(
        string="Esperou (min)", compute="_compute_tempo_esperado",
        store=True, readonly=True, help="Minutos desde a entrada na fila.")

    nivel_espera = fields.Selection(
        [("ok", "No prazo"), ("alerta", "Atenção"), ("critico", "Crítico")],
        string="Espera", compute="_compute_espera_corrente", help="Amarelo e vermelho conforme os limites de espera configurados.")

    #: Vem da triagem. Quanto maior, mais cedo na fila.
    prioridade = fields.Integer(
        string="Prioridade", compute="_compute_prioridade", store=True,
        help="Preferência legal (gestante, idoso, PCD) pesa mais que "
             "ordem de chegada. O alerta clínico NÃO entra: sinalizar "
             "não é reordenar, e a clínica não atende urgências.")

    chamado_por_id = fields.Many2one(
        "res.users", string="Chamado por", readonly=True, copy=False,
        help="Quem clicou em chamar. Quando o paciente diz 'ninguém me "
             "chamou', é por aqui que se responde.")

    #: Espelhos para a tela decidir cor e ordem sem navegar relação —
    #: `invisible="consulta_id.triagem_tem_alerta"` não funciona no
    #: Odoo 19, o validador exige campo do próprio modelo.
    #: Continua espelhado para SINALIZAR — não para ordenar.
    #: Quem atende precisa ver que há alerta antes de chamar.
    tem_alerta_clinico = fields.Boolean(
        related="consulta_id.triagem_tem_alerta", store=True,
        string="Alerta clínico")
    is_preferencial = fields.Boolean(
        related="consulta_id.is_preferencial", store=True,
        string="Preferencial")
    valor_pendente = fields.Monetary(
        related="consulta_id.valor_total", string="A receber",
        readonly=True)
    currency_id = fields.Many2one(
        related="consulta_id.company_id.currency_id", readonly=True)

    # ------------------------------------------------------------------
    # ══════════════════════════════════════════════════════════════════
    # **DOIS computes, não um.**
    #
    # `tempo_esperado_min` é `store=True`; os outros dois não. Um único
    # compute para os três produzia dois avisos em todo carregamento:
    #
    #   inconsistent 'compute_sudo' for computed fields
    #   accessing tempo_espera_min, nivel_espera may recompute and
    #   update tempo_esperado_min
    #
    # A segunda linha é o que importa: **ler um campo REESCREVIA outro
    # armazenado**, com o privilégio de quem leu. Campo armazenado
    # recebe `compute_sudo=True` por padrão; os não armazenados, não —
    # e o Odoo não sabe qual usar quando compartilham método.
    #
    # Separado em 31/08/2026. O que os dois têm em comum vive em
    # `_gz_minutos_de_espera`, para o cálculo não divergir.
    # ══════════════════════════════════════════════════════════════════

    def _gz_minutos_de_espera(self, agora=None):
        """Minutos decorridos e se a espera já terminou.

        Devolve `(minutos, terminou)`. Método único porque os dois
        computes precisam do mesmo número — duas contas dariam
        respostas diferentes no mesmo segundo.
        """
        self.ensure_one()
        if not self.hora_entrada_fila:
            return 0, False
        if self.hora_chamada:
            fim = self.hora_chamada
            terminou = True
        else:
            fim = agora or fields.Datetime.now()
            terminou = False
        minutos = int((fim - self.hora_entrada_fila).total_seconds() // 60)
        return max(minutos, 0), terminou

    @api.depends("hora_entrada_fila", "hora_chamada",
                 "company_id.gz_espera_alerta_min",
                 "company_id.gz_espera_critico_min")
    def _compute_espera_corrente(self):
        """Os NÃO armazenados: quanto espera agora e em que nível."""
        agora = fields.Datetime.now()
        for rec in self:
            minutos, terminou = rec._gz_minutos_de_espera(agora)
            rec.tempo_espera_min = 0 if terminou else minutos

            # O nível olha o tempo CORRENTE quando ainda espera, e o
            # concluído depois — assim o relatório histórico mostra
            # quem estourou o prazo, não só quem está estourando agora.
            referencia = rec.tempo_espera_min or rec.tempo_esperado_min
            empresa = rec.company_id or self.env.company
            critico = empresa.gz_espera_critico_min or 40
            alerta = empresa.gz_espera_alerta_min or 20
            rec.nivel_espera = (
                "critico" if referencia >= critico
                else "alerta" if referencia >= alerta
                else "ok")

    @api.depends("hora_entrada_fila", "hora_chamada")
    def _compute_tempo_esperado(self):
        """O ARMAZENADO: quanto o paciente esperou, congelado.

        Só muda quando o paciente é chamado — daí o `depends` mais
        curto. O limiar da empresa não entra: mudar a configuração não
        deve reescrever o histórico de quem já foi atendido.
        """
        for rec in self:
            minutos, terminou = rec._gz_minutos_de_espera()
            rec.tempo_esperado_min = minutos if terminou else 0

    @api.depends("is_preferencial")
    def _compute_prioridade(self):
        """Preferência legal > ordem de chegada. Só isso.

        Gestante, idoso, PCD e lactante furam a fila — é direito, e a
        clínica respeita. O alerta clínico NÃO entra aqui: quem tem
        sinais alterados precisa de emergência, e subir na fila da
        consulta eletiva não é a resposta certa nem a que a clínica
        pode dar.

        **Inteiro e não Boolean**, mesmo com um critério só: se um dia
        houver encaixe ou retorno com prioridade, entra sem reescrever
        a ordenação. O 10 deixa espaço abaixo e acima.
        """
        for rec in self:
            rec.prioridade = 10 if rec.is_preferencial else 0

    # ------------------------------------------------------------------
    def action_chamar(self):
        """Registra QUEM chamou, além de quando.

        `super()` faz o trabalho; aqui só guardamos o autor. Sem isso,
        "ninguém me chamou" não tinha resposta — e numa fila com três
        profissionais e uma recepção, isso acontece.
        """
        resultado = super().action_chamar()
        self.write({"chamado_por_id": self.env.user.id})
        return resultado

    # ------------------------------------------------------------------
    @api.private
    @api.model
    def gz_posicao_na_fila(self, consulta):
        """Quantos estão à frente deste paciente, e quantos ao todo.

        Para o portal — decidido em 30/08/2026 que mostra a posição.

        **Conta pela MESMA ordem da fila** (`_order`), não por hora de
        chegada: se a triagem priorizou alguém, o associado precisa ver
        o número real, não um que o sistema não vai cumprir.

        Devolve `None` quando ele não está esperando — a tela não deve
        mostrar "posição 0", que sugere que já foi chamado.
        """
        if not consulta:
            return None
        entrada = self.sudo().search([
            ("consulta_id", "=", consulta.id),
            ("hora_chamada", "=", False),
        ], limit=1)
        if not entrada:
            return None

        mesma_fila = self.sudo().search([
            ("company_id", "=", entrada.company_id.id),
            ("etapa", "=", entrada.etapa),
            ("hora_chamada", "=", False),
        ])
        ordenada = mesma_fila.sorted(
            key=lambda r: (-r.prioridade, r.hora_entrada_fila))
        try:
            indice = list(ordenada).index(entrada)
        except ValueError:
            return None
        return {
            "posicao": indice + 1,
            "total": len(ordenada),
            "a_frente": indice,
            "esperando_ha": entrada.tempo_espera_min,
            "etapa": dict(entrada._fields["etapa"].selection).get(
                entrada.etapa, entrada.etapa),
        }


class GzClinicaConsulta(models.Model):
    """Espelha o tempo de espera na consulta.

    **Por que aqui.** A tela "Fila de Atendimento" que a recepção usa
    lista `gz.clinica.consulta`, não `gz.clinica.fila` — descoberto ao
    procurar onde pôr a decoração. Sem estes campos, o tempo existiria
    só na tela que ninguém abre.

    Não armazenado: muda a cada segundo, e armazenar obrigaria a
    recalcular a base inteira a cada minuto.
    """

    _inherit = "gz.clinica.consulta"

    gz_espera_min = fields.Integer(
        string="Esperando há (min)", compute="_compute_gz_espera", help="Minutos desde o check-in.")
    gz_espera_nivel = fields.Selection(
        [("ok", "No prazo"), ("alerta", "Atenção"), ("critico", "Crítico")],
        string="Espera", compute="_compute_gz_espera", help="Situação da espera conforme os limites da clínica.")

    def _compute_gz_espera(self):
        """Lê a entrada de fila ABERTA mais recente.

        Aberta porque o paciente passa pela fila duas vezes — triagem e
        atendimento. A que interessa é aquela em que ele está agora.
        """
        Fila = self.env["gz.clinica.fila"].sudo()

        # UMA consulta para toda a lista. Este compute roda na fila da
        # recepção, que é a tela mais aberta do dia — um `search` por
        # paciente fazia trinta consultas por carregamento.
        por_consulta = {}
        if self.ids:
            for e in Fila.search([
                    ("consulta_id", "in", self.ids),
                    ("hora_chamada", "=", False),
            ], order="hora_entrada_fila desc"):
                # A mais RECENTE de cada consulta: o paciente passa pela
                # fila duas vezes (triagem e atendimento), e a que
                # interessa é aquela em que ele está agora.
                por_consulta.setdefault(e.consulta_id.id, e)

        for rec in self:
            rec.gz_espera_min = 0
            rec.gz_espera_nivel = "ok"
            entrada = por_consulta.get(rec.id)
            if entrada:
                rec.gz_espera_min = entrada.tempo_espera_min
                rec.gz_espera_nivel = entrada.nivel_espera
