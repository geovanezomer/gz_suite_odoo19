# -*- coding: utf-8 -*-
# Validação de agenda das consultas.
#
# Fica em arquivo separado (e não dentro de consulta.py) porque é um
# bloco coeso e grande o suficiente pra merecer isolamento: quem for
# mexer nas regras de agenda mexe só aqui, sem navegar no modelo
# principal de consulta que já tem centenas de linhas.
#
# QUATRO REGRAS, DUAS CATEGORIAS
# -------------------------------
# Flexíveis (o encaixe ignora):
#   1. Consulta dentro da disponibilidade semanal do profissional
#
# Rígidas (o encaixe NÃO ignora):
#   2. Profissional não pode estar ausente (férias/feriado/licença)
#   3. Profissional não pode ter duas consultas no mesmo horário
#   4. Consultório não pode receber duas consultas no mesmo horário
#
# A distinção é deliberada. Encaixe existe pra flexibilizar o HORÁRIO
# de um profissional que está na clínica — não pra clonar o médico nem
# pra teletransportá-lo de volta das férias. Deixar o encaixe furar as
# regras rígidas transformaria o campo num "ignorar tudo", e a validação
# perderia sentido: na primeira dificuldade a recepção marcaria encaixe.

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from .gz_marcas import gz_marca

# Estados que NÃO ocupam agenda — consulta cancelada ou com falta
# libera o horário para outro paciente. Finalizada OCUPA: duas das quatro
# buscas antigas a liberavam, e a grade oferecia o horário que o
# salvamento recusava (upgrade clínico, T1a).
ESTADOS_LIVRES = ("cancelada", "falta")

# Duração máxima de uma consulta (`_check_duracao`). Serve de limite
# inferior da busca de conflito: sem ele, o índice (profissional_id,
# data_hora) varreria todo o histórico anterior ao horário pedido.
DURACAO_MAXIMA = timedelta(hours=8)


class ConsultaAgendaValidacao(models.Model):
    _inherit = "gz.clinica.consulta"

    # `is_encaixe` foi para `consulta_tipo.py` (onda 0 do upgrade
    # clínico): o encaixe passa a ser um dos tipos de agendamento. As
    # regras abaixo continuam lendo o campo — ele é do mesmo modelo.
    encaixe_motivo = fields.Char(
        "Motivo do encaixe",
        copy=False,
        help="Fica registrado no histórico para auditoria da agenda.",
    )

    # A15: o interruptor "Autorizar sala compartilhada" só aparece quando
    # há conflito de sala. Sempre visível, vira caixinha marcada por
    # reflexo — e deixa de ser decisão.
    gz_conflito_sala = fields.Boolean(
        "Sala ocupada no horário",
        compute="_compute_gz_conflito_sala",
        help="Há outra consulta no mesmo consultório neste horário "
             "(contando o tempo de limpeza da sala). Só então o formulário "
             "oferece \"Autorizar sala compartilhada\".")

    @api.depends("data_hora", "duracao_minutos", "consultorio_id",
                 "consultorio_id.permite_simultaneo",
                 "consultorio_id.duracao_limpeza_minutos",
                 "profissional_id", "is_encaixe", "estado")
    def _compute_gz_conflito_sala(self):
        # Campo só do formulário (um registro por vez): a busca é a do
        # motor, a mesma do salvamento.
        for rec in self:
            inicio, fim = rec._gz_janela() if rec.data_hora else (None, None)
            rec.gz_conflito_sala = bool(
                inicio and rec.consultorio_id
                and rec.estado not in ESTADOS_LIVRES
                and rec._gz_conflitos(
                    inicio, fim, consultorio_id=rec.consultorio_id.id,
                    excluir_ids=rec.ids,
                    ignorar_profissional_id=(
                        rec.profissional_id.id if rec.is_encaixe else False),
                    limite=1))

    # ────────────────────────────────────────────────────────────────
    # O motor: UMA busca de conflito (upgrade clínico, T1a)
    # ────────────────────────────────────────────────────────────────
    def _gz_conflitos(self, inicio, fim, profissional_id=False,
                      consultorio_id=False, excluir_ids=(),
                      ignorar_profissional_id=False, limite=None):
        """Consultas que ocupam o profissional e/ou a sala no intervalo.

        É a única busca de conflito da agenda (decisao_admin §3.4). Usam
        este método as constraints, o onchange, o aviso no chatter, a
        grade de vagas (portal, app, extensão, MCP) e o interruptor da
        sala compartilhada. Antes eram quatro buscas, e cada uma errava
        num ponto: duas liberavam a consulta finalizada, três ignoravam a
        limpeza da sala.

        :param inicio, fim: intervalo em UTC (datetime ou texto do ORM).
        :param profissional_id: id do hr.employee — consultas dele que se
            sobrepõem ao intervalo.
        :param consultorio_id: id da sala — consultas nela, com o tempo de
            limpeza estendendo a janela NOS DOIS SENTIDOS (a anterior
            precisa terminar cedo o bastante e esta precisa liberar a sala
            a tempo da seguinte). Sala que comporta vários pacientes
            (`permite_simultaneo`) não conflita.
        :param excluir_ids: ids a ignorar (a própria consulta; id de
            registro novo, ainda sem gravar, é descartado).
        :param ignorar_profissional_id: no ramo da SALA, ignora as
            consultas deste profissional — é o encaixe, em que a sala está
            ocupada pela própria agenda dele.
        :param limite: teto da busca (1 basta para "há conflito?").
        :return: recordset, no ambiente de quem chamou, em ordem de
            horário. Com os dois recursos informados, a união.

        A busca roda com `sudo()` DEPOIS de montado o domínio: a regra
        rígida (médico em dois lugares, sala com dois pacientes) não pode
        depender de quem está logado. O médico só enxerga as próprias
        consultas e, sem isso, marcaria por cima do colega na mesma sala.
        Quem mostra o conflito na tela usa `_gz_descrever_conflito`, que
        não expõe paciente de consulta que o usuário não lê.
        """
        Consulta = self.env["gz.clinica.consulta"]
        if not inicio or not fim or not (profissional_id or consultorio_id):
            return Consulta
        inicio = fields.Datetime.to_datetime(inicio)
        fim = fields.Datetime.to_datetime(fim)

        ramos = []
        if profissional_id:
            ramos.append([
                ("profissional_id", "=", int(profissional_id)),
                ("data_hora", "<", fim),
                ("data_hora", ">=", inicio - DURACAO_MAXIMA),
                ("data_hora_fim", ">", inicio),
            ])
        if consultorio_id:
            sala = self.env["gz.clinica.consultorio"].sudo().browse(
                int(consultorio_id)).exists()
            if sala and not sala.permite_simultaneo:
                folga = timedelta(minutes=sala.duracao_limpeza_minutos or 0)
                ramo = [
                    ("consultorio_id", "=", sala.id),
                    ("data_hora", "<", fim + folga),
                    ("data_hora", ">=", inicio - folga - DURACAO_MAXIMA),
                    ("data_hora_fim", ">", inicio - folga),
                ]
                if ignorar_profissional_id:
                    ramo.append(("profissional_id", "!=",
                                 int(ignorar_profissional_id)))
                ramos.append(ramo)
        if not ramos:
            return Consulta

        dominio = [("estado", "not in", ESTADOS_LIVRES)]
        # Id de registro em memória (onchange) é NewId, que não é int; e
        # False é instância de int em Python — por isso os dois testes.
        excluir = [i for i in (excluir_ids or ())
                   if isinstance(i, int) and not isinstance(i, bool) and i]
        if excluir:
            dominio.append(("id", "not in", excluir))
        dominio = Domain.AND([dominio, Domain.OR(ramos)])
        achados = Consulta.sudo().search(
            dominio, order="data_hora, id", limit=limite)
        return achados.with_env(self.env)

    def _gz_descrever_conflito(self, conflito):
        """Dados para a mensagem de conflito, sem vazar paciente alheio.

        O motor enxerga a agenda inteira (`sudo`); quem lê a mensagem, não
        necessariamente. Para o médico, a consulta de um colega na mesma
        sala aparece como "outro paciente" — o horário e o profissional
        bastam para ele decidir.
        """
        visivel = conflito.has_access("read")
        dados = conflito.sudo()
        return {
            "codigo": dados.name or "",
            "prof": dados.profissional_id.name or _("(sem profissional)"),
            "paciente": (dados.paciente_id.name if visivel
                         else _("outro paciente")) or _("(sem paciente)"),
            "quando": dados._fmt_datetime(dados.data_hora),
            "hora": (dados._gz_local(dados.data_hora).strftime("%H:%M")
                     if dados.data_hora else "—"),
            "dur": dados.duracao_minutos or 30,
        }

    # ────────────────────────────────────────────────────────────────
    # Helpers
    # ────────────────────────────────────────────────────────────────
    def _intervalo(self):
        """Retorna (inicio, fim) da consulta como datetimes UTC naive."""
        self.ensure_one()
        if not self.data_hora:
            return None, None
        duracao = self.duracao_minutos or 30
        return self.data_hora, self.data_hora + timedelta(minutes=duracao)

    def _hora_local_decimal(self, dt):
        """Converte datetime UTC para hora decimal no fuso da FILIAL.

        A disponibilidade é cadastrada em horário LOCAL (quem digita
        "8.0" quer dizer 8h da manhã na clínica). O Odoo guarda
        datetimes em UTC. Era o fuso do USUÁRIO: a recepção com o
        navegador em UTC via a agenda três horas deslocada (T1a).
        """
        local = self._gz_local(dt)
        return local, local.hour + local.minute / 60.0

    # ────────────────────────────────────────────────────────────────
    # 1. Disponibilidade semanal (flexível — encaixe ignora)
    # ────────────────────────────────────────────────────────────────
    @api.constrains(
        "data_hora", "duracao_minutos", "profissional_id",
        "estado", "is_encaixe",
    )
    def _check_disponibilidade_profissional(self):
        for rec in self:
            if rec.estado in ESTADOS_LIVRES:
                continue
            if rec.is_encaixe:
                continue
            # Interruptor por empresa: permite instalar o módulo sem
            # travar a operação. A clínica cadastra a disponibilidade
            # dos profissionais com calma e só então liga a validação.
            # Sem isso, instalar em produção bloquearia TODO agendamento
            # até alguém terminar de preencher as agendas.
            empresa = rec.company_id or rec.env.company
            if not empresa.gz_validar_agenda_profissional:
                continue
            if not (rec.data_hora and rec.profissional_id):
                continue

            inicio, fim = rec._intervalo()
            inicio_local, h_ini = rec._hora_local_decimal(inicio)
            fim_local, h_fim = rec._hora_local_decimal(fim)
            if fim_local.date() > inicio_local.date():
                h_fim += 24   # termina depois da meia-noite local

            # weekday(): 0=segunda ... 6=domingo — bate com o Selection
            # do modelo de disponibilidade.
            dia_semana = str(inicio_local.weekday())

            # `sudo`: a faixa é configuração da agenda, e a recepção (que
            # agenda) não tem leitura do modelo — nem a ficha privada do
            # profissional, onde a lista mora.
            profissional = rec.profissional_id.sudo()
            faixas = profissional.disponibilidade_ids.filtered(
                lambda d: d.dia_semana == dia_semana
            )

            if not faixas:
                raise ValidationError(_(
                    "%(prof)s não atende %(dia)s.\n\n"
                    "Agenda cadastrada: %(agenda)s\n\n"
                    "Para agendar assim mesmo, marque \"Encaixe (fora da agenda)\"."
                ) % {
                    "prof": profissional.name,
                    "dia": rec._nome_dia(dia_semana),
                    "agenda": rec._resumo_agenda(profissional) or "nenhuma",
                })

            # A consulta INTEIRA precisa caber na faixa — não basta o
            # início. Consulta de 30min começando 11h50 numa faixa que
            # acaba 12h invade o almoço do profissional.
            cabe = any(
                faixa.hora_inicio <= h_ini and h_fim <= faixa.hora_fim
                for faixa in faixas
            )
            if not cabe:
                raise ValidationError(_(
                    "%(prof)s atende %(dia)s em: %(faixas)s.\n\n"
                    "A consulta solicitada (%(ini)s às %(fim)s, %(dur)smin) "
                    "não cabe nesse horário.\n\n"
                    "Para agendar assim mesmo, marque \"Encaixe (fora da agenda)\"."
                ) % {
                    "prof": profissional.name,
                    "dia": rec._nome_dia(dia_semana),
                    "faixas": ", ".join(
                        "%s–%s" % (rec._fmt_hora(f.hora_inicio),
                                   rec._fmt_hora(f.hora_fim))
                        for f in faixas
                    ),
                    "ini": rec._fmt_hora(h_ini),
                    "fim": rec._fmt_hora(h_fim % 24),
                    "dur": rec.duracao_minutos or 30,
                })

    # ────────────────────────────────────────────────────────────────
    # 2. Ausências (rígida — encaixe NÃO ignora)
    # ────────────────────────────────────────────────────────────────
    @api.constrains(
        "data_hora", "duracao_minutos", "profissional_id", "estado",
    )
    def _check_ausencia_profissional(self):
        # A REVERSÃO da falta automática (ausência registrada depois) passa
        # a consulta por "agendada" antes de "cancelada", e essa passagem
        # disparava esta validação: registrar a ausência falhava sempre
        # que a rotina já tinha marcado faltas no dia (26/09/2026). O
        # fluxo interno vem marcado, e a regra continua valendo para quem
        # tenta AGENDAR em dia de ausência. FH1: só a sentinela do servidor.
        if gz_marca(self.env, "gz_recompute_interno"):
            return
        Ausencia = self.env["gz.clinica.profissional.ausencia"]
        for rec in self:
            if rec.estado in ESTADOS_LIVRES:
                continue
            if not (rec.data_hora and rec.profissional_id):
                continue

            inicio, fim = rec._intervalo()
            conflito = Ausencia.conflita_com(
                rec.profissional_id, inicio, fim).sudo()
            if conflito:
                rotulos = dict(Ausencia._fields["motivo"].selection)
                raise ValidationError(_(
                    "%(prof)s está indisponível nesta data.\n\n"
                    "Motivo: %(motivo)s (%(periodo)s)%(obs)s\n\n"
                    "Ausências não podem ser contornadas com encaixe."
                ) % {
                    "prof": rec.profissional_id.name,
                    "motivo": rotulos.get(conflito.motivo, conflito.motivo),
                    "periodo": (
                        conflito.data_inicio.strftime("%d/%m/%Y")
                        if conflito.data_inicio == conflito.data_fim
                        else "%s a %s" % (
                            conflito.data_inicio.strftime("%d/%m/%Y"),
                            conflito.data_fim.strftime("%d/%m/%Y"),
                        )
                    ),
                    "obs": (" — %s" % conflito.observacao
                            if conflito.observacao else ""),
                })

    # ────────────────────────────────────────────────────────────────
    # 3. Conflito de profissional (rígida)
    # ────────────────────────────────────────────────────────────────
    @api.constrains(
        "data_hora", "duracao_minutos", "profissional_id", "estado",
    )
    def _check_conflito_profissional(self):
        for rec in self:
            if rec.estado in ESTADOS_LIVRES:
                continue
            # ENCAIXE (decidido em 22/09/2026): dois pacientes no mesmo
            # horário do mesmo profissional, com motivo registrado. Era
            # recusado aqui mesmo com motivo — só a checagem de
            # DISPONIBILIDADE respeitava o encaixe —, e o encaixe mais
            # comum ("o paciente com dor, junto com o das 10h") não
            # tinha como entrar. O motivo é obrigatório
            # (`_check_encaixe_motivo`) e fica no histórico.
            if rec.is_encaixe:
                continue
            if not (rec.data_hora and rec.profissional_id):
                continue

            conflito = rec._buscar_conflito(
                campo="profissional_id",
                valor=rec.profissional_id.id,
            )
            if conflito:
                dados = rec._gz_descrever_conflito(conflito)
                raise ValidationError(_(
                    "%(prof)s já tem consulta neste horário:\n\n"
                    "%(paciente)s — %(quando)s (%(dur)smin)\n\n"
                    "Escolha outro horário ou outro profissional."
                ) % dict(dados, prof=rec.profissional_id.name))

    # ────────────────────────────────────────────────────────────────
    # 4. Conflito de consultório (rígida)
    # ────────────────────────────────────────────────────────────────
    @api.constrains(
        "data_hora", "duracao_minutos", "consultorio_id", "estado",
        "gz_sobreposicao_ok",
    )
    def _check_conflito_consultorio(self):
        """Consultório ocupado — com saída consciente.

        Esta validação já existia e bloqueava sem alternativa. Depois foi
        criada uma segunda, em consulta.py, que respeitava o campo
        gz_sobreposicao_ok — duas constraints para a MESMA regra, e a
        mais antiga vencia porque roda antes.

        Resultado: marcar "Autorizar sobreposição" não adiantava nada. A
        tela oferecia uma saída que o sistema recusava.

        Unificado aqui, que é onde a regra sempre esteve. As exceções
        deliberadas:

        * ``gz_sobreposicao_ok`` — alguém decidiu conscientemente, e o
          chatter registra quem foi. Impedir de vez empurraria a
          recepção a agendar por fora do sistema.
        * ``permite_simultaneo`` na sala — curativo, coleta e vacina
          comportam vários pacientes; cobrar exclusividade ali seria
          alarme falso diário (o motor já não acusa).
        """
        for rec in self:
            if rec.estado in ESTADOS_LIVRES:
                continue
            if not (rec.data_hora and rec.consultorio_id):
                continue
            if rec.gz_sobreposicao_ok:
                continue

            # No encaixe, a sala está ocupada PELO MESMO profissional — é
            # a mesma consulta dele que se estende. Conflito com OUTRO
            # profissional na sala continua valendo: dois médicos na
            # mesma sala não é encaixe.
            conflito = rec._buscar_conflito(
                campo="consultorio_id",
                valor=rec.consultorio_id.id,
                ignorar_profissional=(rec.profissional_id.id
                                      if rec.is_encaixe else False),
            )
            if conflito:
                raise ValidationError(_(
                    "O consultório %(sala)s já está ocupado neste horário:\n\n"
                    "%(prof)s com %(paciente)s — %(quando)s (%(dur)smin)\n\n"
                    "Se ainda assim precisar agendar — remarcação em cima "
                    "da hora, procedimento rápido, sala que comporta os "
                    "dois —, marque «Autorizar sobreposição». Fica "
                    "registrado quem autorizou.\n\n"
                    "Isso vale para a SALA. Dois atendimentos do mesmo "
                    "profissional no mesmo horário continuam bloqueados."
                ) % dict(rec._gz_descrever_conflito(conflito),
                         sala=rec.consultorio_id.name))

    def _buscar_conflito(self, campo, valor, ignorar_profissional=False):
        """Primeira consulta que sobrepõe o horário desta, por `campo`
        ("profissional_id" ou "consultorio_id").

        Delegação ao motor (`_gz_conflitos`), mantida pelo nome antigo:
        constraints e testes a chamam. A regra — estados livres, limpeza
        da sala nos dois sentidos, sala coletiva — mora lá.
        """
        self.ensure_one()
        inicio, fim = self._intervalo()
        return self._gz_conflitos(
            inicio, fim, excluir_ids=self.ids, limite=1,
            ignorar_profissional_id=ignorar_profissional,
            **{campo: valor})

    # ────────────────────────────────────────────────────────────────
    # Sanidade básica
    # ────────────────────────────────────────────────────────────────
    @api.constrains("duracao_minutos")
    def _check_duracao(self):
        """Duração zero ou negativa quebra TODA a lógica de agenda:
        o intervalo da consulta fica vazio ou invertido, e nenhuma
        detecção de conflito funciona (um intervalo de tamanho zero
        nunca sobrepõe nada). Achado da auditoria — o campo tinha
        default 30 mas nada impedia salvar 0."""
        for rec in self:
            if rec.duracao_minutos is not None and rec.duracao_minutos <= 0:
                raise ValidationError(_(
                    "A duração da consulta deve ser maior que zero."
                ))
            if rec.duracao_minutos and rec.duracao_minutos > 8 * 60:
                raise ValidationError(_(
                    "Duração de %s minutos parece incorreta "
                    "(mais de 8 horas). Verifique o valor."
                ) % rec.duracao_minutos)

    # ────────────────────────────────────────────────────────────────
    # Guarda de transição de estado
    # ────────────────────────────────────────────────────────────────
    def action_reabrir(self):
        """Sobrescreve para BLOQUEAR reabertura de consulta finalizada.

        Achado da auditoria: o método original escrevia
        `estado = "agendada"` sem verificar nada. A view escondia o
        botão quando a consulta estava finalizada, mas view não é
        validação — qualquer chamada via API, importação, extensão ou
        automação conseguia reabrir um atendimento já concluído,
        violando a imutabilidade do registro (CFM 1.821/2007) e
        zerando a auditoria clínica.
        """
        for rec in self:
            if rec.estado == "finalizada":
                raise UserError(_(
                    "Não é possível reabrir uma consulta finalizada por "
                    "aqui.\n\nRegistros de atendimento concluído são "
                    "imutáveis (CFM 1.821/2007).\n\nQuando houver erro "
                    "de registro que PRECISA ser corrigido, o "
                    "Administrador da Clínica usa o botão \"Reabrir com "
                    "justificativa\": "
                    "ele exige o motivo, preserva o prontuário atual como "
                    "versão e deixa a alteração rastreável.\n\nPara novo "
                    "atendimento, agende uma consulta ou um retorno."
                ))
            if rec.estado not in ("cancelada", "falta"):
                raise UserError(_(
                    "Só é possível reabrir consultas canceladas ou com falta. "
                    "Esta consulta está em '%s'."
                ) % dict(rec._fields["estado"].selection).get(
                    rec.estado, rec.estado
                ))
        return super().action_reabrir()

    def action_marcar_falta(self):
        """Sobrescreve para impedir marcar falta em consulta já
        finalizada ou em andamento — se o paciente está sendo atendido,
        ele obviamente não faltou. Mesmo problema do action_reabrir:
        a view protegia, o modelo não."""
        for rec in self:
            if rec.estado == "finalizada":
                raise UserError(_(
                    "Não é possível marcar falta em consulta finalizada — "
                    "o paciente foi atendido."
                ))
            if rec.estado in ("em_triagem", "em_atendimento"):
                raise UserError(_(
                    "O paciente está em atendimento. Não faz sentido "
                    "marcar falta."
                ))
        return super().action_marcar_falta()

    # ────────────────────────────────────────────────────────────────
    # Registro do encaixe no histórico
    # ────────────────────────────────────────────────────────────────
    @api.constrains("is_encaixe", "encaixe_motivo")
    def _check_encaixe_motivo(self):
        for rec in self:
            if rec.is_encaixe and not (rec.encaixe_motivo or "").strip():
                raise ValidationError(_(
                    "Informe o motivo do encaixe.\n\n"
                    "Encaixes ficam registrados para o gestor analisar a "
                    "agenda — excesso de encaixes indica que a "
                    "disponibilidade cadastrada não reflete a realidade."
                ))

    # ────────────────────────────────────────────────────────────────
    # Formatação
    # ────────────────────────────────────────────────────────────────
    @staticmethod
    def _fmt_hora(valor):
        horas = int(valor)
        minutos = int(round((valor - horas) * 60))
        if minutos == 60:
            horas, minutos = horas + 1, 0
        return f"{horas:02d}:{minutos:02d}"

    def _fmt_datetime(self, dt):
        """Data e hora no fuso da filial da consulta (era o do usuário)."""
        if not dt:
            return "—"
        return self._gz_local(dt).strftime("%d/%m/%Y %H:%M")

    @staticmethod
    def _nome_dia(dia_semana):
        return {
            "0": "às segundas-feiras",
            "1": "às terças-feiras",
            "2": "às quartas-feiras",
            "3": "às quintas-feiras",
            "4": "às sextas-feiras",
            "5": "aos sábados",
            "6": "aos domingos",
        }.get(str(dia_semana), "neste dia")

    def _resumo_agenda(self, profissional):
        """Texto amigável com a agenda semanal — entra na mensagem de
        erro para a recepção saber quando pode marcar sem ter que
        abrir o cadastro do profissional."""
        nomes = {
            "0": "Seg", "1": "Ter", "2": "Qua", "3": "Qui",
            "4": "Sex", "5": "Sáb", "6": "Dom",
        }
        partes = []
        for disp in profissional.sudo().disponibilidade_ids.sorted(
            key=lambda d: (d.dia_semana, d.hora_inicio)
        ):
            partes.append(
                f"{nomes.get(disp.dia_semana, '?')} "
                f"{self._fmt_hora(disp.hora_inicio)}–"
                f"{self._fmt_hora(disp.hora_fim)}"
            )
        return " · ".join(partes)
