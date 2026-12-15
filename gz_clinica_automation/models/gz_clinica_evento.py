# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""A clínica e o motor de réguas — o que sobrou depois da decisão Q7.

Q7 (dono, 11/11/2026): UM motor de mensagens para a clínica, a fila do
`gz_clinica_whatsapp`. Esta ponte declarava três fontes de evento para as
réguas do `gz_automation` (`clinica.consulta_proxima`,
`clinica.consulta_finalizada`, `clinica.retorno_previsto`) — um segundo
motor falando com o paciente, que precisava de cada correção em dobro (a A1
foi feita nos dois) e não sabia quem tem as mensagens suspensas (ENG-02). As
fontes saíram; a migração 19.0.5.0.0 arquivou as réguas que havia. O
`gz_automation` segue para RH e cobrança.

Fica aqui a INTERPRETAÇÃO da resposta do paciente, que o webhook do Whats MKT
chama por duck typing (`_rotear_resposta_de_regua`):
`gz_registrar_confirmacao` e `gz_registrar_nps`.
"""
from markupsafe import Markup

from odoo import models

from odoo.addons.gz_clinica.models.consulta_confirmacao import (
    ESTADOS_SEM_CONFIRMACAO,
)


class GzClinicaConsulta(models.Model):
    _inherit = "gz.clinica.consulta"

    # gz_confirmada / gz_confirmada_em MOVIDOS para o gz_clinica
    # (consulta_confirmacao.py, upgrade clínico T6, decisões D11/D12).
    #
    # Mesmo defeito que o gz_nps teve (abaixo): a API e o app, que vivem
    # no gz_clinica, gravavam um campo desta ponte. E havia mais dois
    # campos para a mesma pergunta (`wl_confirmacao` no WhatsApp e
    # `gz_confirmada_paciente` no portal). O selo agora é um só, e um
    # método só grava: `gz_marcar_confirmacao(situacao, canal)`.
    #
    # Sem pre-migração: o gz_clinica já declarava o campo desde a onda 0,
    # então ele tem o próprio xmlid; quando esta declaração sai, só o
    # xmlid daqui é removido — a coluna e os valores ficam.
    #
    # gz_nps MOVIDO para o gz_clinica (consulta_avaliacao.py).
    #
    # Estava aqui, e a API do app — que vive no gz_clinica — gravava
    # nele. Só que o gz_clinica NÃO depende desta ponte: ela é
    # auto_install e existe para LIGAR clínica e automação, não o
    # contrário. Numa base sem ela instalada, avaliar pelo app quebrava
    # com campo inexistente.
    #
    # Avaliação é dado do atendimento, não da automação. A régua apenas
    # pergunta; a resposta pertence ao prontuário.

    def gz_registrar_confirmacao(self, resposta):
        """Interpreta a resposta do paciente à confirmação.

        Chamado por duck typing pelo webhook do Whats MKT
        (`whatsapp_mkt/controllers/wl_webhook.py`, `_rotear_resposta_de_regua`)
        quando o paciente responde à régua `clinica.consulta_proxima`. O
        nome e o retorno ficam: True quando entendeu, False quando não.

        Aqui só se INTERPRETA o texto. Quem grava é
        `gz_marcar_confirmacao`, do gz_clinica, com o canal WhatsApp — a
        regra de negócio vive num lugar só, o mesmo do webhook da clínica,
        do portal e do botão "Confirmado por telefone".

        Tolerante de propósito, pelo mesmo motivo do opt-out: o paciente
        escreve "sim", "SIM!", "confirmo", "vou sim" — e uma comparação
        exata trataria todas como não-resposta, deixando a recepção
        ligando para quem já tinha confirmado.

        Quem diz que NÃO vem tem prioridade na checagem: é a informação
        acionável, a que libera a vaga. Errar para o lado de "desmarcou"
        custa um telefonema; errar para "confirmada" custa a cadeira
        vazia.

        Consulta já encerrada (cancelada, falta, finalizada) não é
        interpretada: o "sim" atrasado não confirma o que não vai
        acontecer. O webhook registra a resposta no envio da régua de
        qualquer forma.
        """
        self.ensure_one()
        texto = (resposta or "").strip().lower()
        if not texto or self.estado in ESTADOS_SEM_CONFIRMACAO:
            return False

        nao = ("nao", "não", "n", "cancelar", "desmarcar", "remarcar",
               "nao vou", "não vou", "nao posso", "não posso")
        sim = ("sim", "s", "confirmo", "confirmado", "ok", "vou",
               "estarei", "certo", "isso")

        palavras = set(texto.replace("!", " ").replace(".", " ").split())
        if palavras & set(nao) or any(t in texto for t in nao if " " in t):
            self.gz_marcar_confirmacao("desmarcou", "whatsapp")
            # `Markup(...) % x` escapa o texto do paciente e preserva a
            # quebra de linha nossa. Com str puro o Odoo escapava TUDO e
            # o "<br/>" aparecia literal no histórico.
            self.message_post(body=Markup(self.env._(
                "📵 Paciente avisou que não vem: %s<br/>"
                "A vaga pode ser reoferecida.")) % resposta)
            return True

        if palavras & set(sim):
            self.gz_marcar_confirmacao("confirmada", "whatsapp")
            self.message_post(body=self.env._(
                "✅ Presença confirmada pelo paciente."))
            return True

        return False

    def gz_registrar_nps(self, resposta):
        """Extrai a nota da resposta e delega o registro.

        Aceita só o primeiro número de 0 a 10 encontrado. Resposta de
        pesquisa costuma vir como "9" ou "nota 8" — texto sem número não
        vira nota zero, que seria pior que não registrar nada.

        O resto do texto vira COMENTÁRIO: "8, demorou muito" tem a nota
        e o motivo, e jogar o motivo fora deixaria só o sintoma.

        Quem grava é gz_registrar_avaliacao, no gz_clinica. Aqui só se
        interpreta a resposta do WhatsApp — a regra de negócio vive num
        lugar só, senão diverge no primeiro ajuste.
        """
        self.ensure_one()
        import re
        texto = (resposta or "").strip()
        for token in re.findall(r"\b(\d{1,2})\b", texto):
            valor = int(token)
            if 0 <= valor <= 10:
                comentario = re.sub(r"^\W*%s\W*" % token, "", texto, count=1)
                return self.gz_registrar_avaliacao(valor, comentario.strip())
        return False
