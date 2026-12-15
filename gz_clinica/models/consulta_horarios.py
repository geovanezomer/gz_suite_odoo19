# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Horários livres de um profissional — a pergunta que o app faz.

Por que isto é a peça central
-----------------------------
O consulta_agenda.py já valida tudo na hora de SALVAR: disponibilidade
semanal, ausência, conflito de profissional, conflito de consultório,
duração. É a defesa correta, e funciona.

Mas ela responde "não" depois que alguém escolheu. Para uma
recepcionista treinada isso basta — ela sabe a agenda de cabeça e erra
pouco. Para um paciente no celular, tentar-e-errar é a experiência
inteira: ele escolhe um horário, o sistema recusa, ele tenta outro.

O que falta é a pergunta invertida: **quais horários EXISTEM?** Esta é a
única forma de o app mostrar uma grade e o paciente tocar num horário
que já se sabe válido.

O princípio: uma fonte de verdade
---------------------------------
Este arquivo NÃO reimplementa as regras. Ele monta os candidatos a
partir da disponibilidade e depois usa as MESMAS verificações do
consulta_agenda para descartar — ausência, conflito de profissional,
conflito de sala.

Duplicar a lógica seria o caminho curto e o erro clássico: a grade
mostraria horários que o salvamento recusa, ou esconderia horários
válidos. E divergiria na primeira vez que alguém mudasse uma regra num
lugar só.

Deliberadamente fora
--------------------
Sem cache. A agenda muda o tempo todo — outra recepcionista agendando,
paciente cancelando pelo app — e grade em cache mostra vaga que já não
existe. O custo de recalcular é uma busca indexada por dia.
"""
import logging
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from .gz_marcas import gz_marca

_logger = logging.getLogger(__name__)

# Granularidade padrão da grade. 30 min é o intervalo típico de consulta
# e o que a maioria das clínicas usa como bloco mínimo.
PASSO_PADRAO = 30

# Teto de dias que uma consulta pode ser buscada à frente. Existe para
# uma chamada mal-intencionada (ou um bug no app) não varrer dois anos
# de agenda numa requisição.
HORIZONTE_MAXIMO_DIAS = 180


def _minutos_livres(inicio, fim, cortes):
    """Minutos da faixa [inicio, fim) (horas decimais) que sobram depois de
    tirar os `cortes` (lista de pares em horas). Os cortes podem se
    sobrepor entre si: conta-se a UNIÃO, não a soma — duas ausências
    parciais no mesmo horário não descontam duas vezes."""
    pedacos = sorted(
        (max(inicio, a), min(fim, b)) for a, b in cortes
        if a < fim and b > inicio)
    ocupado = 0.0
    atual = None
    for a, b in pedacos:
        if atual is None or a > atual[1]:
            if atual is not None:
                ocupado += atual[1] - atual[0]
            atual = [a, b]
        else:
            atual[1] = max(atual[1], b)
    if atual is not None:
        ocupado += atual[1] - atual[0]
    return max(0.0, (fim - inicio) - ocupado) * 60.0


class ConsultaHorarios(models.Model):
    _inherit = "gz.clinica.consulta"

    # ------------------------------------------------------------------
    # API pública — é isto que portal, app, extensão e MCP consomem
    # ------------------------------------------------------------------
    @api.private
    @api.model
    def gz_horarios_disponiveis(self, profissional_id, data,
                                duracao_minutos=None, consultorio_id=None,
                                tipo_consulta_id=None):
        """Horários livres de um profissional num dia — a GRADE ÚNICA.

        :param profissional_id: id do hr.employee
        :param data: date ou string 'YYYY-MM-DD' (dia LOCAL da filial)
        :param tipo_consulta_id: serviço; define a duração da vaga. Sem
            ele, vale o serviço padrão do profissional e, por fim, o passo
            da grade — a mesma cascata da consulta criada sem serviço.
        :param duracao_minutos: duração pretendida (manda sobre o serviço)
        :param consultorio_id: quando informado, a sala a conferir no
            lugar da sala da faixa de disponibilidade

        Devolve lista de dicionários (contrato mantido no upgrade)::

            [{'inicio': '2026-08-20 13:00:00',   # UTC, para gravar
              'fim': '2026-08-20 13:30:00',
              'hora_local': '10:00',             # para exibir
              'consultorio_id': 3}, ...]

        **Fuso da EMPRESA do profissional** (T1a). Era o do usuário: quem
        perguntava com o navegador em UTC recebia outra grade, e o portal,
        que cria com `sudo()`, herdava o fuso do usuário do portal.

        Descarta exatamente o que o salvamento recusa — dia fechado,
        ausência, consulta do profissional, sala ocupada contando a
        limpeza —, chamando as MESMAS peças (`_gz_conflitos`,
        `conflita_com`, `gz_fechado_em`). Sem isso a grade mostraria vaga
        que o salvamento recusa, e o paciente escolheria para levar erro.

        Lê a agenda com `sudo()` (domínio montado antes): a vaga depende de
        TODAS as consultas, não só das que quem pergunta enxerga. A
        resposta só tem horários e a sala — nada do paciente.
        """
        profissional = self.env["hr.employee"].sudo().browse(
            int(profissional_id or 0)).exists()
        if not profissional:
            return []

        dia = fields.Date.to_date(data)
        if not dia:
            return []

        # Dia que não abre — passado, sem faixa, feriado ou recesso,
        # ausência de dia inteiro — some da grade em silêncio. Quem
        # precisa explicar (portal, extensão, MCP) pede o motivo a
        # `_gz_motivo_sem_vaga`, o mesmo teste.
        if self._gz_motivo_sem_vaga(profissional, dia):
            return []

        empresa = profissional.company_id or self.env.company
        tipo = self.env["gz.clinica.tipo.consulta"].sudo().browse(
            int(tipo_consulta_id)).exists() if tipo_consulta_id else None
        duracao = int(duracao_minutos or 0) or self._gz_duracao_padrao(
            profissional, tipo)
        sala_pedida = int(consultorio_id) if consultorio_id else False

        agora = fields.Datetime.now()
        livres = []
        for inicio_utc, fim_utc, sala_id in self._gz_blocos_do_dia(
                profissional, dia, duracao, company=empresa):
            if inicio_utc <= agora:
                continue          # já passou hoje
            alvo_sala = sala_pedida or sala_id
            if self._gz_bloco_ocupado(profissional, inicio_utc, fim_utc,
                                      alvo_sala):
                continue
            livres.append({
                "inicio": fields.Datetime.to_string(inicio_utc),
                "fim": fields.Datetime.to_string(fim_utc),
                "hora_local": self._gz_local(
                    inicio_utc, company=empresa).strftime("%H:%M"),
                "consultorio_id": alvo_sala or False,
            })
        return livres

    @api.private
    @api.model
    def gz_proximos_horarios(self, profissional_id, dias=14,
                             duracao_minutos=None, limite=None):
        """Varre os próximos dias e devolve o que houver de livre.

        O app pede isto ao abrir a tela: "quando dá para marcar?".
        Perguntar dia a dia obrigaria o cliente a fazer catorze
        chamadas, e a primeira vaga costuma estar a três ou quatro dias.

        Para quando encontra ``limite`` vagas: mostrar as próximas seis
        resolve a decisão do paciente, e varrer o mês inteiro para
        exibir seis é trabalho jogado fora.

        "Hoje" é o da filial do profissional, não o do usuário.
        """
        profissional = self.env["hr.employee"].sudo().browse(
            int(profissional_id or 0)).exists()
        if not profissional:
            return []
        dias = min(int(dias or 14), HORIZONTE_MAXIMO_DIAS)
        hoje = (profissional.company_id or self.env.company)._gz_hoje()
        resultado = []
        for offset in range(dias):
            dia = hoje + timedelta(days=offset)
            vagas = self.gz_horarios_disponiveis(
                profissional.id, dia, duracao_minutos)
            if vagas:
                resultado.append({
                    "data": fields.Date.to_string(dia),
                    "dia_semana": dia.strftime("%A"),
                    "vagas": vagas,
                })
            if limite and sum(len(d["vagas"]) for d in resultado) >= limite:
                break
        return resultado

    @api.model
    def _gz_motivo_sem_vaga(self, profissional, dia):
        """Por que o dia não tem agenda? Texto para o paciente, ou False.

        Explica o que é estrutural: data passada, profissional que não
        atende naquele dia da semana, clínica fechada (feriado, recesso)
        e ausência de dia inteiro. Devolve False quando o dia abre — aí,
        se não houver vaga, é porque a agenda encheu, e quem chama diz
        isso com as próprias palavras.

        O motivo da ausência (férias, licença) não aparece: é dado do
        profissional, e o paciente só precisa saber que naquele dia não
        dá. O nome do feriado aparece — é público e evita o telefonema.
        """
        if not isinstance(profissional, models.BaseModel):
            profissional = self.env["hr.employee"].browse(
                int(profissional or 0))
        profissional = profissional.sudo().exists()[:1]
        dia = fields.Date.to_date(dia)
        if not profissional or not dia:
            return False
        empresa = profissional.company_id or self.env.company

        if dia < empresa._gz_hoje():
            return _("A data já passou.")
        tem_faixa = self.env[
            "gz.clinica.profissional.disponibilidade"].sudo().search_count([
                ("profissional_id", "=", profissional.id),
                ("dia_semana", "=", str(dia.weekday())),
            ], limit=1)
        if not tem_faixa:
            return _("%s não atende neste dia da semana.") % profissional.name
        fechado = self.env["gz.clinica.fechamento"].gz_fechado_em(
            dia, profissional, empresa)
        if fechado:
            return _("A clínica não atende em %(dia)s: %(motivo)s.",
                     dia=dia.strftime("%d/%m/%Y"), motivo=fechado.name)
        # A mesma regra de ausência do salvamento, no dia local inteiro.
        ausencia = self.env["gz.clinica.profissional.ausencia"].conflita_com(
            profissional,
            self._gz_para_utc(dia, 0.0, company=empresa),
            self._gz_para_utc(dia + timedelta(days=1), 0.0, company=empresa))
        if ausencia and ausencia.sudo().dia_inteiro:
            return _("%s não atende nesta data.") % profissional.name
        return False

    @api.private
    @api.model
    def gz_capacidade_minutos(self, profissionais, data_inicio, data_fim):
        """Minutos de agenda que cada profissional OFERECE no período.

        :param profissionais: recordset de hr.employee (ou lista de ids)
        :param data_inicio, data_fim: datas LOCAIS, inclusivas
        :return: ``{employee_id: minutos}``

        Faixas semanais de disponibilidade, menos os dias fechados da
        filial do profissional (feriado, recesso, fechamento parcial em
        que ele está), menos as ausências — de dia inteiro, o dia todo; as
        parciais, só a parte que cai dentro da faixa. É o denominador da
        ocupação (painel e retrato diário): agenda que não existe não pode
        contar como agenda vazia.

        Conta em horário local, sem passar por UTC: faixa, ausência e
        fechamento são todos cadastrados no relógio da clínica.
        """
        Employee = self.env["hr.employee"].sudo()
        if isinstance(profissionais, models.BaseModel):
            profs = profissionais.sudo()
        elif isinstance(profissionais, int):
            profs = Employee.browse(profissionais)
        else:
            profs = Employee.browse([int(i) for i in (profissionais or [])])
        profs = profs.exists()
        de = fields.Date.to_date(data_inicio)
        ate = fields.Date.to_date(data_fim)
        resultado = {prof.id: 0 for prof in profs}
        if not profs or not de or not ate or ate < de:
            return resultado

        faixas = self.env["gz.clinica.profissional.disponibilidade"].sudo(
        ).search([("profissional_id", "in", profs.ids)])
        ausencias = self.env["gz.clinica.profissional.ausencia"].sudo(
        ).search([
            ("profissional_id", "in", profs.ids),
            ("data_inicio", "<=", ate),
            ("data_fim", ">=", de),
        ])
        Fechamento = self.env["gz.clinica.fechamento"]
        for prof in profs:
            minhas = faixas.filtered(lambda f, p=prof: f.profissional_id == p)
            if not minhas:
                continue
            fechados = Fechamento.gz_dias_fechados(
                de, ate, prof, prof.company_id or self.env.company)
            aus_prof = ausencias.filtered(
                lambda a, p=prof: a.profissional_id == p)
            total = 0.0
            dia = de
            while dia <= ate:
                if dia not in fechados:
                    do_dia = aus_prof.filtered(
                        lambda a, d=dia: a.data_inicio <= d <= a.data_fim)
                    if not do_dia.filtered("dia_inteiro"):
                        cortes = [(a.hora_inicio, a.hora_fim) for a in do_dia]
                        semana = str(dia.weekday())
                        for faixa in minhas.filtered(
                                lambda f, s=semana: f.dia_semana == s):
                            total += _minutos_livres(
                                faixa.hora_inicio, faixa.hora_fim, cortes)
                dia += timedelta(days=1)
            resultado[prof.id] = int(round(total))
        return resultado

    # ------------------------------------------------------------------
    # Montagem dos candidatos
    # ------------------------------------------------------------------
    @api.model
    def _gz_duracao_padrao(self, profissional, tipo_consulta=None):
        """Duração da vaga, do mais específico ao mais geral.

        **O defeito que isto corrigiu.** A versão anterior lia
        ``getattr(profissional, "duracao_consulta_padrao", 0)`` — campo
        que **não existe em modelo nenhum** do portfólio. O `getattr`
        devolvia 0, o `or` caía no PASSO_PADRAO, e a função sempre
        respondia o mesmo valor: a duração nunca foi respeitada.

        Cascata (a mesma da consulta criada sem serviço, decisao_admin
        §3.2): serviço informado → serviço padrão do profissional → passo
        da grade. O portal pergunta a grade sem serviço e cria a consulta
        com o serviço padrão do profissional: se a grade usasse outra
        duração, a vaga de 30 min viraria consulta de 60 e atropelaria a
        seguinte.

        **Um helper só** (integrador da onda 1, A16): o "serviço padrão" é
        o de `_gz_servico_padrao` — o MESMO que o `create` põe na consulta
        sem serviço (ficha → primeiro da área → primeiro cadastrado). Antes
        a grade olhava só a ficha: profissional sem serviço padrão tinha
        vaga de 30 min e consulta com a duração do primeiro serviço da
        área. A duração da consulta (`_gz_duracao_do_servico`) também
        delega a este método.
        """
        if tipo_consulta and tipo_consulta.duracao_padrao:
            return int(round(tipo_consulta.duracao_padrao))
        # Só agora: `_gz_servico_padrao` pode ir ao banco (primeiro da área).
        padrao = self._gz_servico_padrao(
            profissional or self.env["hr.employee"])
        if padrao.duracao_padrao:
            return int(round(padrao.duracao_padrao))
        return PASSO_PADRAO

    @api.model
    def _gz_blocos_do_dia(self, profissional, dia, duracao, company=None):
        """Fatia a disponibilidade semanal em blocos de ``duracao``, com
        passo de PASSO_PADRAO, no fuso da filial (`company` → a do
        profissional → a ativa).

        Devolve [(inicio_utc, fim_utc, consultorio_id), ...].

        O último bloco só entra se COUBER inteiro na janela: oferecer
        14h30 numa agenda que termina 15h para consulta de 60 min
        significa terminar depois da hora, e é assim que o atraso do
        dia começa.
        """
        empresa = company or profissional.company_id or self.env.company
        faixas = self.env["gz.clinica.profissional.disponibilidade"].sudo(
        ).search([
            ("profissional_id", "=", profissional.id),
            ("dia_semana", "=", str(dia.weekday())),
        ])
        blocos = []
        for faixa in faixas:
            atual = self._gz_para_utc(dia, faixa.hora_inicio, company=empresa)
            fim_faixa = self._gz_para_utc(dia, faixa.hora_fim, company=empresa)
            if not atual or not fim_faixa:
                continue
            while atual + timedelta(minutes=duracao) <= fim_faixa:
                blocos.append((atual, atual + timedelta(minutes=duracao),
                               faixa.consultorio_id.id or False))
                atual += timedelta(minutes=PASSO_PADRAO)
        return sorted(blocos)

    @api.model
    def _gz_para_utc(self, dia, hora_decimal, company=None):
        """Converte (data, hora local decimal) para datetime UTC naive.

        A disponibilidade é cadastrada em hora LOCAL — a recepção pensa
        "atende das 8 às 12". O banco guarda UTC. O fuso é o da filial:
        `company` → a da consulta → a ativa (mesma ordem de `_gz_local`).
        Era o do usuário logado.
        """
        if hora_decimal is None:
            return None
        horas = int(hora_decimal)
        minutos = int(round((hora_decimal - horas) * 60))
        if minutos == 60:
            horas, minutos = horas + 1, 0
        if horas >= 24:
            horas, minutos = 23, 59
        local = datetime.combine(fields.Date.to_date(dia),
                                 time(hour=horas, minute=minutos))
        return self._gz_local_para_utc(local, company=company)

    @api.model
    def _gz_local_para_utc(self, naive_local, company=None):
        """Local naive → UTC naive, pelo fuso da filial.

        Implementado à parte porque o caminho do Odoo vai só de UTC para
        local. Aqui é o outro, e fazer na mão é onde se erra: o pulo do
        horário de verão faz um horário local não existir ou existir duas
        vezes.
        """
        empresa = company or self[:1].company_id or self.env.company
        fuso = empresa._gz_fuso()
        try:
            localizado = fuso.localize(naive_local, is_dst=None)
        except (pytz.AmbiguousTimeError, pytz.NonExistentTimeError):
            # Hora que se repete ou não existe na virada do horário de
            # verão. Ignorar o bloco é o comportamento certo: oferecer
            # um horário que o relógio pulou geraria consulta impossível.
            _logger.info(
                "GZ agenda: horário local %s não existe ou é ambíguo no "
                "fuso %s — bloco descartado.", naive_local, fuso)
            return None
        return localizado.astimezone(pytz.UTC).replace(tzinfo=None)

    # ------------------------------------------------------------------
    # Descarte — as regras do salvamento, pelo mesmo motor
    # ------------------------------------------------------------------
    @api.model
    def _gz_bloco_ocupado(self, profissional, inicio, fim, consultorio_id):
        """Um bloco candidato está tomado?

        Delegação ao motor: a busca de conflito é `_gz_conflitos` (a das
        constraints, com a limpeza da sala e a consulta finalizada
        ocupando) e a ausência é `conflita_com`. Grade com critério próprio
        mostraria vaga que o salvamento recusa.
        """
        if self._gz_conflitos(inicio, fim, profissional_id=profissional.id,
                              consultorio_id=consultorio_id, limite=1):
            return True
        return self._gz_profissional_ausente(profissional, inicio, fim)

    @api.model
    def _gz_profissional_ausente(self, profissional, inicio, fim):
        """Férias, licença, congresso — ausência de meio período inclusive.

        Delega a `Ausencia.conflita_com()`, o mesmo método da constraint de
        salvamento: a ausência de meio período bloqueia só a sua faixa, e
        na data LOCAL.
        """
        Ausencia = self.env["gz.clinica.profissional.ausencia"]
        return bool(Ausencia.conflita_com(profissional, inicio, fim))


class ConsultaPassado(models.Model):
    """Agendamento retroativo, tratado à parte."""

    _inherit = "gz.clinica.consulta"

    @api.constrains("data_hora", "estado")
    def _check_gz_data_passado(self):
        """Impede agendar no passado — com duas exceções deliberadas.

        **Registro retroativo é legítimo**: o atendimento aconteceu e
        alguém lança depois, com a data real. Por isso a regra só vale
        para consulta AGENDADA — estado que afirma "vai acontecer".

        **A margem de uma hora** existe porque o caso comum não é fraude,
        é a recepção cadastrando o paciente que já está na sala. Bloquear
        por dez minutos de atraso faria a recepção mentir a data para o
        sistema aceitar, e aí o horário registrado deixa de valer.
        """
        # gz_recompute_interno: escrita do sistema, não agendamento.
        #
        # O cron de faltas precisa que consultas AGENDADAS fiquem no
        # passado — é a definição de falta. E o teste que o exercita
        # move data_hora para trás de propósito.
        #
        # Sem esta saída, a constraint impediria o próprio mecanismo que
        # ela deveria acompanhar: agendar para o passado é erro de
        # recepção; consulta que ficou no passado esperando o cron é o
        # funcionamento normal. FH1: só a sentinela do servidor
        # (`gz_marcas.MARCA`) — o `True` de uma RPC não abre a regra.
        if gz_marca(self.env, "gz_recompute_interno"):
            return

        limite = fields.Datetime.subtract(fields.Datetime.now(), hours=1)
        for rec in self:
            if rec.estado != "agendada":
                continue
            if rec.data_hora and rec.data_hora < limite:
                raise UserError(_(
                    "Não é possível AGENDAR para uma data que já passou "
                    "(%(quando)s).\n\n"
                    "Se o atendimento já aconteceu e você está apenas "
                    "registrando, mude a situação da consulta — o "
                    "histórico aceita data retroativa. O bloqueio existe "
                    "só para agendamento futuro.",
                    quando=rec._gz_local(rec.data_hora).strftime(
                        "%d/%m/%Y %H:%M")))
