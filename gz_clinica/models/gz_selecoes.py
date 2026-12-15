# -*- coding: utf-8 -*-
"""Constantes de seleção da clínica — fonte única (upgrade clínico, 12/10/2026).

Python puro, sem modelo: tipos de agendamento, canais, motivos de
cancelamento, confirmação, situação do paciente e motivos de contato.
Quem precisa de uma destas listas importa daqui —

    from .gz_selecoes import TIPOS_AGENDAMENTO
    from odoo.addons.gz_clinica.models.gz_selecoes import CANAIS

— em vez de repetir a lista. Duas cópias da mesma seleção divergem na
primeira alteração, e a divergência aparece como valor recusado num canal
e aceito no outro.
"""

TIPOS_AGENDAMENTO = [("consulta", "Consulta"), ("retorno", "Retorno"), ("urgencia", "Urgência"),
                     ("encaixe", "Encaixe"), ("teleatendimento", "Teleatendimento"),
                     ("sessao", "Sessão de procedimento")]
CANAIS = [("recepcao", "Recepção"), ("telefone", "Telefone"), ("whatsapp", "WhatsApp (extensão)"),
          ("portal", "Portal"), ("app", "Aplicativo"), ("assistente", "Assistente (MCP)"),
          ("lista_espera", "Lista de espera")]
MOTIVOS_CANCELAMENTO = [("paciente_desmarcou", "Paciente desmarcou (imprevisto)"),
                        ("paciente_resolveu", "Paciente melhorou / resolveu em outro lugar"),
                        ("profissional_ausente", "Profissional indisponível"),
                        ("clinica_desmarcou", "Clínica reorganizou a agenda"),
                        ("erro_agendamento", "Agendado por engano"), ("outro", "Outro")]
# os 4 códigos antigos (MCP mcp_agenda.py:28, recepção api.py:869-872) continuam válidos
QUEM_CANCELOU = [("paciente", "Paciente"), ("clinica", "Clínica"), ("profissional", "Profissional")]
QUEM_POR_MOTIVO = {"paciente_desmarcou": "paciente", "paciente_resolveu": "paciente",
                   "profissional_ausente": "profissional", "clinica_desmarcou": "clinica",
                   "erro_agendamento": "clinica"}   # "outro": paciente se o canal for portal/app/whatsapp; senão clínica
CONFIRMACAO = [("aguardando", "Aguardando resposta"), ("confirmada", "Confirmada"),
               ("desmarcou", "Avisou que não vem")]   # valores e rótulos atuais de gz_clinica_evento.py:113-117
CONFIRMACAO_CANAL = [("whatsapp", "WhatsApp"), ("portal", "Portal"), ("app", "Aplicativo"),
                     ("telefone", "Telefone"), ("presencial", "Presencial"), ("assistente", "Assistente (MCP)")]
SITUACAO_PACIENTE = [("ativo", "Ativo"), ("em_risco", "Em risco"), ("inativo", "Inativo"),
                     ("nunca", "Nunca atendido")]
MOTIVOS_CONTATO = [("confirmacao", "Confirmar consulta de amanhã"), ("desmarcou", "Avisou que não vem"),
                   ("retorno", "Retorno vencido"), ("falta", "Faltou e não remarcou"),
                   ("orcamento", "Orçamento em aberto"), ("tratamento", "Tratamento sem agendamento"),
                   ("em_risco", "Paciente em risco"), ("inativo", "Paciente inativo"),
                   ("aniversario", "Aniversariante da semana")]
CONTATO_OPERACIONAL = ("confirmacao", "desmarcou", "retorno", "falta", "orcamento", "tratamento")
CONTATO_RELACIONAMENTO = ("em_risco", "inativo", "aniversario")
