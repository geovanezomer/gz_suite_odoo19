# -*- coding: utf-8 -*-
"""A CHAVE contra o clique duplo do motor de família (D4; obra ARQ, F3, E1 — `05_desenho_motor.md`
decisão 10, §1.3 passos 2 e 8; REV-3).

Generaliza o código de ato da Gestão de Contratos (`gz_portal_recepcao/models/ato.py`,
`gz.recepcao.ato`, que morre na E7): a prévia devolve uma `chave`; o canal a devolve no `efetivar`.
A chave fica gravada COM O RESULTADO, e só quando o resultado é `ok=True` (REV-3: a recusa não
prende a chave — "família ocupada, tente de novo" tenta de verdade). A segunda chamada com a mesma
chave devolve o mesmo resultado com `repetido=True`, sem refazer nada.

Por que SQL com `ON CONFLICT DO NOTHING` (o molde do balcão): dois cliques chegam juntos; o segundo
espera o índice único até o primeiro confirmar; sob REPEATABLE READ o PostgreSQL recusa então o
`INSERT` ("could not serialize") e o Odoo repete a requisição inteira (`service.model.retrying`),
desfazendo o que o segundo gravou — na repetição, a leitura da chave já acha o resultado.
"""
import json
from datetime import timedelta

from odoo import api, fields, models

#: quantos dias a chave fica guardada (só serve contra a repetição)
GUARDA_DIAS = 90


class GzClinicaAto(models.Model):
    _name = "gz.clinica.ato"
    _description = "Motor de família: chave contra o clique duplo (com o resultado)"
    _order = "id desc"
    _log_access = False

    chave = fields.Char(required=True, readonly=True, index=True)
    usuario_id = fields.Many2one("res.users", readonly=True, ondelete="set null")
    acao = fields.Char(readonly=True)
    vinculo_id = fields.Integer(readonly=True, help="O vínculo sobre o qual se agiu (id).")
    canal = fields.Char(readonly=True)
    resultado = fields.Json(readonly=True)
    data = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)

    _chave_unica = models.Constraint("UNIQUE(chave)", "Chave de ato repetida.")

    @api.model
    def _gz_ler(self, chave, acao=None, vinculo_id=None):
        """O resultado gravado com esta `chave`, ou None. Só LÊ (REV-3). BUG-1 (C2): com `acao` e
        `vinculo_id`, a chave gravada para OUTRA ação ou outro vínculo devolve False (quem chama
        recusa) — nunca o resultado de outro ato."""
        if not chave:
            return None
        self.env.cr.execute("SELECT resultado, acao, vinculo_id FROM gz_clinica_ato "
                            "WHERE chave = %s", (chave,))
        linha = self.env.cr.fetchone()
        if not linha:
            return None
        valor, gravada, vinculo = linha
        if (acao is not None and gravada != acao) or (
                vinculo_id is not None and (vinculo or None) != (vinculo_id or None)):
            return False
        return json.loads(valor) if isinstance(valor, str) else valor

    @api.model
    def _gz_gravar(self, chave, acao, vinculo_id, canal, resultado):
        """Grava a chave com o resultado (só `ok=True`; quem chama garante). True: gravou agora;
        False: a chave já existia (outra transação gravou primeiro)."""
        self.env.cr.execute(
            """INSERT INTO gz_clinica_ato (chave, usuario_id, acao, vinculo_id, canal, resultado,
                                           data)
               VALUES (%s, %s, %s, %s, %s, %s, (now() AT TIME ZONE 'UTC'))
               ON CONFLICT (chave) DO NOTHING RETURNING id""",
            (chave, self.env.uid, acao, vinculo_id or None, canal,
             json.dumps(resultado, default=str)), log_exceptions=False)
        return bool(self.env.cr.fetchone())

    @api.model
    def _gz_expurgar(self):
        """Rotina: apaga as chaves com mais de `GUARDA_DIAS` dias."""
        limite = fields.Datetime.now() - timedelta(days=GUARDA_DIAS)
        self.env.cr.execute("DELETE FROM gz_clinica_ato WHERE data < %s", (limite,))
        return True
