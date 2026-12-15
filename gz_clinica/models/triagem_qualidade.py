# -*- coding: utf-8 -*-
"""Validação dos sinais vitais, tempo de triagem e série histórica.

**Os achados da varredura de 30/08/2026:**

`temperatura` era `Float` e `pressao_sistolica` era `Integer`, sem
nenhuma faixa. Um dedo trocado — PA 1900, temperatura 365 — entrava e
disparava alerta vermelho falso. Pior: temperatura 3,7 não disparava
nada, porque a regra de hipotermia exigia `> 0 and < 35.5`.

**Alerta falso treina quem atende a ignorar os verdadeiros.** É o pior
desfecho de uma verificação, e o mesmo princípio que governa os
verificadores estáticos deste projeto.

A triagem também não media o próprio tempo, e os sinais vitais ficavam
presos na triagem do dia — quem quisesse ver a evolução da pressão de
um hipertenso abria triagem por triagem.

**As faixas são AMPLAS de propósito.** Não são limites clínicos de
normalidade — são limites de plausibilidade fisiológica. Recusar PA
sistólica de 240 seria recusar um caso real; recusar 1900 é impedir
erro de digitação. A diferença entre as duas coisas é o que torna a
regra usável.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

#: Faixas de PLAUSIBILIDADE, não de normalidade.
#:
#: Os extremos vêm da literatura de casos registrados, com folga: PA
#: sistólica documentada já passou de 300 em crise hipertensiva, e
#: temperatura de 13,7 °C foi sobrevivida em hipotermia acidental.
#: Recusar esses valores seria recusar o caso raro que mais precisa de
#: registro.
FAIXAS = {
    "pressao_sistolica": (40, 300, "PA sistólica", "mmHg"),
    "pressao_diastolica": (20, 200, "PA diastólica", "mmHg"),
    "frequencia_cardiaca": (20, 300, "frequência cardíaca", "bpm"),
    "frequencia_respiratoria": (4, 80, "frequência respiratória", "irpm"),
    "temperatura": (25.0, 45.0, "temperatura", "°C"),
    "saturacao_o2": (40, 100, "saturação", "%"),
    "peso": (0.4, 400.0, "peso", "kg"),
    "altura": (20.0, 260.0, "altura", "cm"),
}


class GzClinicaTriagem(models.Model):
    _inherit = "gz.clinica.triagem"

    #: Quanto durou a triagem em si.
    #:
    #: A triagem é o gargalo típico de uma clínica, e não era medida.
    #: Armazenado porque a pergunta é histórica: "a triagem está
    #: demorando mais do que no mês passado?".
    duracao_min = fields.Integer(
        string="Duração (min)", compute="_compute_duracao", store=True,
        help="Do início ao fim da triagem. Zero enquanto não terminou.")
    hora_fim = fields.Datetime(
        string="Concluída em", readonly=True, copy=False, help="Quando a triagem foi concluída. Mede o tempo de triagem.")

    @api.depends("data_hora", "hora_fim")
    def _compute_duracao(self):
        for rec in self:
            if rec.data_hora and rec.hora_fim:
                rec.duracao_min = max(int(
                    (rec.hora_fim - rec.data_hora).total_seconds() // 60), 0)
            else:
                rec.duracao_min = 0

    # ------------------------------------------------------------------
    @api.constrains(*FAIXAS.keys())
    def _check_sinais_plausiveis(self):
        """Recusa o que só pode ser erro de digitação.

        Zero e vazio passam: são "não aferido", e obrigar a aferir tudo
        faria o enfermeiro inventar número — que é pior que campo
        vazio.
        """
        for rec in self:
            for campo, (minimo, maximo, rotulo, unidade) in FAIXAS.items():
                valor = rec[campo]
                if not valor:
                    continue
                if valor < minimo or valor > maximo:
                    raise ValidationError(_(
                        "%(rotulo)s de %(valor)s %(unidade)s está fora "
                        "da faixa possível (%(min)s a %(max)s).\n\n"
                        "Confira o que foi digitado — um valor "
                        "implausível dispara alerta falso, e alerta "
                        "falso faz quem atende ignorar os verdadeiros."
                    ) % {"rotulo": rotulo, "valor": valor,
                         "unidade": unidade, "min": minimo, "max": maximo})

    @api.constrains("pressao_sistolica", "pressao_diastolica")
    def _check_pressao_coerente(self):
        """Sistólica tem que ser maior que diastólica.

        Inverter os dois é o erro de digitação mais comum na aferição —
        e passa por qualquer faixa, porque ambos os números são
        plausíveis isoladamente.
        """
        for rec in self:
            if rec.pressao_sistolica and rec.pressao_diastolica and \
                    rec.pressao_sistolica <= rec.pressao_diastolica:
                raise ValidationError(_(
                    "A PA sistólica (%(sis)s) precisa ser maior que a "
                    "diastólica (%(dia)s). Os valores podem ter sido "
                    "invertidos."
                ) % {"sis": rec.pressao_sistolica,
                     "dia": rec.pressao_diastolica})

    # ------------------------------------------------------------------
    @api.onchange("consulta_id")
    def _onchange_consulta_odontologica(self):
        """Sugere `is_odontologica` a partir do tipo de consulta.

        Antes era só manual: se o enfermeiro esquecesse de marcar, o
        dentista recebia o paciente sem a anamnese que evita
        osteonecrose por bifosfonato.

        **Sugere, não impõe.** `onchange` e não `compute`: há casos em
        que a triagem odontológica é feita numa consulta que o sistema
        não classifica como tal, e travar obrigaria a burlar.
        """
        if not self.consulta_id or self.is_odontologica:
            return
        tipo = self.consulta_id.tipo_consulta_id
        # `odontologica`, com A — conferido no Selection de
        # `tipo_consulta.py`. Supor `odontologico` faria a sugestão
        # nunca disparar, em silêncio.
        if tipo and getattr(tipo, "tipo", "") == "odontologica":
            self.is_odontologica = True


class GzClinicaConsultaTriagemFim(models.Model):
    _inherit = "gz.clinica.consulta"

    def action_concluir_triagem(self, triagem_data=None):
        """Carimba o fim da triagem para o tempo poder ser medido.

        `action_concluir_triagem`, com o parâmetro `triagem_data` —
        conferido no `consulta_fluxo.py`. Eu havia escrito
        `action_finalizar_triagem`, método que não existe: teria
        criado um `super()` órfão que nunca roda, sem erro nenhum.
        """
        resultado = super().action_concluir_triagem(
            triagem_data=triagem_data)
        agora = fields.Datetime.now()
        for rec in self:
            if rec.triagem_id and not rec.triagem_id.hora_fim:
                rec.triagem_id.sudo().hora_fim = agora
        return resultado


class ResPartnerSinaisVitais(models.Model):
    """A série histórica que o prontuário longitudinal precisa.

    Peso, altura, IMC e PA ficavam presos na triagem do dia. Quem
    quisesse ver a evolução da pressão de um hipertenso ao longo do ano
    abria triagem por triagem.

    **Método e não campo computado:** a série é longa e só interessa
    quando alguém pergunta. Um `One2many` armazenado carregaria todas
    as triagens em toda leitura do parceiro.
    """

    _inherit = "res.partner"

    @api.private
    @api.model
    def gz_serie_sinais_vitais(self, paciente_id=None, limite=24):
        """Últimas aferições, da mais recente para a mais antiga.

        Devolve lista de dicionários porque quem consome é tela e API —
        recordset obrigaria cada um a saber os nomes dos campos.

        Privado (reauditoria R1, 16/10/2026): lê a triagem em `sudo` pelo
        id que recebe; por RPC, qualquer usuário (até o portal) recebia os
        sinais vitais de qualquer paciente. Quem chama é Python.
        """
        paciente = self.browse(paciente_id) if paciente_id else self
        if not paciente:
            return []
        triagens = self.env["gz.clinica.triagem"].sudo().search([
            ("paciente_id", "=", paciente.id),
        ], order="data_hora desc", limit=limite)
        return [{
            "data": str(t.data_hora) if t.data_hora else None,
            "peso": t.peso or 0.0,
            "altura": t.altura or 0.0,
            "imc": t.imc or 0.0,
            "pressao": ("%s/%s" % (t.pressao_sistolica, t.pressao_diastolica)
                        if t.pressao_sistolica else ""),
            "pressao_sistolica": t.pressao_sistolica or 0,
            "pressao_diastolica": t.pressao_diastolica or 0,
            "frequencia_cardiaca": t.frequencia_cardiaca or 0,
            "temperatura": t.temperatura or 0.0,
            "saturacao": t.saturacao_o2 or 0,
        } for t in triagens if t.data_hora]
