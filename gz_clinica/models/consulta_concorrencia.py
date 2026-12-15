# -*- coding: utf-8 -*-
"""Trava de concorrência no agendamento.

**O defeito que isto reduz (não fecha: ver "O que a trava NÃO garante"), e
por que ele é invisível em teste.**

A validação de conflito de horário é `@api.constrains` — roda em Python,
dentro da transação. Funciona perfeitamente com um usuário. Com dois
simultâneos, não:

===  ==========================================  ==========================
     Recepcionista A                             Recepcionista B
===  ==========================================  ==========================
1    ``BEGIN``                                   ``BEGIN``
2    busca conflito às 14h → **nenhum**
3                                                busca conflito às 14h → **nenhum**
4    ``INSERT`` consulta 14h → constrains passa
5                                                ``INSERT`` consulta 14h → constrains passa
6    ``COMMIT``                                  ``COMMIT``
===  ==========================================  ==========================

Resultado: **duas consultas no mesmo horário, com o mesmo profissional,
e nenhum erro.** Cada transação viu um banco sem a outra — é o
isolamento fazendo o que deve.

O paciente descobre na sala de espera.

Numa clínica com uma recepcionista isso nunca acontece. Com duas, ou com
recepção mais portal de autoagendamento mais app, acontece — e a
frequência cresce justamente nos horários de pico, que é quando dói
mais.

## Por que advisory lock e não constraint de exclusão

O PostgreSQL tem `EXCLUDE USING gist` com `tstzrange`, que resolveria no
banco de forma elegante. Duas razões para não usar aqui:

1. exige a extensão `btree_gist`, que nem toda hospedagem instala — e
   perder o agendamento porque o provedor não habilitou extensão é um
   modo de falha pior que o problema;
2. o conflito não é só de intervalo: há higienização de sala, há
   `gz_sobreposicao_ok` para quem decide conscientemente encaixar. Regra
   com exceção não cabe em constraint declarativa.

`pg_advisory_xact_lock` serializa apenas as marcações **do mesmo
profissional no mesmo dia**. Duas recepcionistas marcando para médicos
diferentes não esperam uma pela outra — o que importa quando a recepção
está cheia.

O lock é liberado no fim da transação, sempre, inclusive em erro. Não há
lock órfão a limpar.

## O que a trava NÃO garante (BUG-06, 11/11/2026 — risco aceito pelo dono, Q17)

A trava REDUZ a janela, não a fecha. O Odoo abre o cursor em REPEATABLE
READ (`odoo/sql_db.py`): o retrato do banco de cada transação é tirado no
primeiro comando dela — e a sessão, o usuário e a própria consulta já
foram lidos antes do `pg_advisory_xact_lock`. B espera A soltar a trava,
A grava e confirma, B segue com o retrato ANTIGO, não enxerga a consulta
de A, o `@api.constrains` passa e as duas confirmam. Nada força o erro de
serialização (as duas não escrevem uma linha em comum).

Fechar de verdade pediria, depois da trava, um `UPDATE` numa linha por
(recurso, dia) — a segunda transação receberia o erro de serialização e o
Odoo repetiria a requisição já com o retrato novo. Decisão do dono
(11/11/2026, Q17): dois cliques no mesmo profissional/horário no mesmo
segundo são raros numa clínica deste porte; aceitar o risco e só deixar
este comentário verdadeiro.
"""
import hashlib
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class GzClinicaConsultaConcorrencia(models.Model):
    _inherit = "gz.clinica.consulta"

    @api.model
    def _gz_chave_de_lock(self, profissional_id, consultorio_id, dia):
        """Inteiro de 64 bits estável para (recurso, dia).

        `pg_advisory_xact_lock` recebe `bigint`. Derivar de um hash
        garante distribuição uniforme e evita que ids sequenciais
        próximos caiam na mesma chave.

        Trunca em 63 bits porque o valor é assinado — 64 bits cheios
        estouraria em metade dos casos.
        """
        base = "%s|%s|%s" % (profissional_id or 0, consultorio_id or 0, dia)
        digest = hashlib.sha256(base.encode("utf-8")).digest()
        return int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF

    def _gz_empresa_da_trava(self, dados, profissional_id):
        """Filial cujo dia local define a chave: a informada nos valores →
        a da consulta → a do profissional (a mesma que o `create` deriva
        quando não vem informada) → a ativa."""
        if dados.get("company_id"):
            return self.env["res.company"].browse(int(dados["company_id"]))
        if len(self) == 1 and self.company_id:
            return self.company_id
        if profissional_id:
            empresa = self.env["hr.employee"].sudo().browse(
                int(profissional_id)).exists().company_id
            if empresa:
                return empresa
        return self.env.company

    def _gz_travar_agenda(self, vals=None):
        """Serializa quem disputa o mesmo profissional/sala no mesmo dia.

        Chamado ANTES da validação de conflito. A partir daqui, a
        segunda transação espera a primeira terminar. Ela NÃO
        necessariamente enxerga a consulta que a outra criou: no
        REPEATABLE READ o retrato dela foi tirado antes da trava (ver
        "O que a trava NÃO garante" no topo do arquivo; BUG-06, risco
        aceito em 11/11/2026).

        Trava por profissional E por consultório, porque são recursos
        independentes: dois médicos podem disputar a mesma sala.
        """
        dados = vals or {}
        profissional = dados.get("profissional_id") or (
            self.profissional_id.id if len(self) == 1 else None)
        consultorio = dados.get("consultorio_id") or (
            self.consultorio_id.id if len(self) == 1 else None)
        data_hora = dados.get("data_hora") or (
            self.data_hora if len(self) == 1 else None)

        if not data_hora or not (profissional or consultorio):
            # Sem horário ou sem recurso não há o que disputar — e travar
            # à toa faria toda criação de rascunho competir pelo mesmo
            # lock, transformando a proteção em gargalo.
            return

        if isinstance(data_hora, str):
            data_hora = fields.Datetime.to_datetime(data_hora)
        # DIA LOCAL, não UTC.
        #
        # `data_hora` é gravado em UTC. Em Brasília (-03), consultas de
        # 20:30 e 21:00 do mesmo dia caem em 23:30 e 00:00 UTC — dias
        # DIFERENTES —, e as duas transações pediam locks distintos. A
        # serialização não cobria justamente o par da virada, e o defeito
        # é silencioso: o conflito passa e ninguém sabe por quê.
        #
        # Local da FILIAL (T1a), não de quem opera: duas recepcionistas
        # com navegadores em fusos diferentes pediam chaves diferentes
        # para o mesmo horário, e a trava não serializava nada.
        local = self._gz_local(
            data_hora, company=self._gz_empresa_da_trava(dados, profissional))
        dia = local.date().isoformat()

        for recurso, valor in (("prof", profissional), ("sala", consultorio)):
            if not valor:
                continue
            chave = self._gz_chave_de_lock(
                valor if recurso == "prof" else 0,
                valor if recurso == "sala" else 0,
                dia)
            self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (chave,))

    @api.model_create_multi
    def create(self, vals_list):
        """Trava antes de criar.

        O lock precisa vir antes do `super()`: é o `super()` que dispara
        `@api.constrains`, e travar depois seria travar tarde.
        """
        for vals in vals_list:
            self._gz_travar_agenda(vals)
        return super().create(vals_list)

    def write(self, vals):
        """Trava quando o horário ou o recurso muda.

        Remarcação disputa horário tanto quanto marcação nova — e é onde
        o conflito costuma passar despercebido, porque quem remarca não
        está olhando a agenda inteira.
        """
        if {"data_hora", "duracao_minutos", "profissional_id",
                "consultorio_id"} & set(vals):
            for consulta in self:
                consulta._gz_travar_agenda(vals)
        return super().write(vals)
