# -*- coding: utf-8 -*-
"""Concorrência no agendamento.

**O defeito que isto fecha é invisível em teste comum**, e essa é a
parte que importa entender: a validação de conflito é `@api.constrains`,
roda em Python, dentro da transação. Com um usuário funciona sempre.
Com dois simultâneos, cada transação enxerga um banco sem a outra — é o
isolamento fazendo o que deve — e as duas marcações passam.

Resultado: duas consultas no mesmo horário, mesmo profissional, **sem
erro nenhum**. O paciente descobre na sala de espera.

Numa clínica com uma recepcionista isso nunca acontece. Com duas, ou com
recepção mais portal mais app, acontece — e nos horários de pico, que é
quando dói mais.

## Sobre testar isto

`TransactionCase` roda tudo numa transação só, então **não reproduz a
corrida**. Testar de verdade exigiria dois cursores e threads, o que
torna a suíte lenta e intermitente — e teste intermitente é pior que
teste ausente, porque ensina a ignorar falha.

O que estes testes verificam é o **mecanismo**: que o lock é pedido,
com a chave certa, nos momentos certos. A corrida em si está
documentada na docstring do módulo, e a demonstração de que o lock
resolve é propriedade do PostgreSQL, não nossa.
"""

from odoo import fields
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_concorrencia")
class TestConcorrenciaAgenda(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Corrida", "is_paciente": True})
        # `_gz_profissional()` e nao `search([], limit=1)`: o
        # segundo pode devolver um funcionario que NAO e
        # profissional de saude, e ai a agenda e a triagem
        # se comportam diferente do que o teste supoe.
        cls.prof = cls._gz_profissional()


    def _capturar_locks(self):
        """Intercepta as chamadas de advisory lock.

        **Duas tentativas erradas antes desta.**

        `patch.object(type(self.env.cr), "execute", espiao)` substitui o
        método NA CLASSE — então o cursor entra como primeiro
        argumento, e `original(*args)` repassa o cursor como se fosse a
        query. Resultado: `SQL query parameters should be a tuple; got
        Cursor`.

        Trocar a assinatura não resolve, porque o problema não é o
        número de argumentos: é que `original` já está ligado à
        instância e não espera receber o `self` de novo.

        A forma que funciona é substituir o atributo **na instância**:
        `self.env.cr.execute = espiao`. Aí `original` continua sendo o
        método ligado, e o espião recebe só o que a chamada passou.
        """
        chaves = []
        cursor = self.env.cr
        original = cursor.execute

        def espiao(query, params=None, log_exceptions=None):
            if "pg_advisory_xact_lock" in str(query):
                chaves.append(params[0] if params else None)
                return None  # não executa o lock de verdade no teste
            if params is None:
                return original(query)
            return original(query, params)

        class Contexto:
            def __enter__(self_ctx):
                cursor.execute = espiao
                return chaves

            def __exit__(self_ctx, *args):
                # `del` e não `= original`: devolve o método da CLASSE,
                # em vez de deixar uma cópia ligada presa na instância.
                try:
                    del cursor.execute
                except AttributeError:
                    cursor.execute = original
                return False

        return Contexto(), chaves

    # ── A chave ───────────────────────────────────────────────────────

    def test_chave_e_estavel(self):
        """Mesma entrada, mesma chave — senão o lock não serializa nada."""
        a = self.Consulta._gz_chave_de_lock(7, 0, "2026-08-25")
        b = self.Consulta._gz_chave_de_lock(7, 0, "2026-08-25")
        self.assertEqual(a, b)

    def test_chave_cabe_em_bigint_assinado(self):
        """`pg_advisory_xact_lock` recebe bigint. 64 bits cheios
        estouraria em metade dos casos, porque o valor é assinado."""
        chave = self.Consulta._gz_chave_de_lock(999999, 888888, "2026-12-31")
        self.assertGreaterEqual(chave, 0)
        self.assertLess(chave, 2 ** 63)

    def test_profissionais_diferentes_nao_disputam(self):
        """Duas recepcionistas marcando para médicos diferentes não
        podem esperar uma pela outra — é o que importa quando a recepção
        está cheia."""
        a = self.Consulta._gz_chave_de_lock(1, 0, "2026-08-25")
        b = self.Consulta._gz_chave_de_lock(2, 0, "2026-08-25")
        self.assertNotEqual(a, b)

    def test_dias_diferentes_nao_disputam(self):
        a = self.Consulta._gz_chave_de_lock(1, 0, "2026-08-25")
        b = self.Consulta._gz_chave_de_lock(1, 0, "2026-08-26")
        self.assertNotEqual(a, b)

    def test_profissional_e_sala_tem_chaves_distintas(self):
        """São recursos independentes: dois médicos podem disputar a
        mesma sala."""
        prof = self.Consulta._gz_chave_de_lock(5, 0, "2026-08-25")
        sala = self.Consulta._gz_chave_de_lock(0, 5, "2026-08-25")
        self.assertNotEqual(prof, sala)

    # ── Quando o lock é pedido ────────────────────────────────────────

    def test_criar_com_horario_trava(self):
        espiao, chaves = self._capturar_locks()
        with espiao:
            self.Consulta.create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.prof.id,
                "data_hora": fields.Datetime.now(),
            })
        self.assertTrue(chaves, "O lock tem que ser pedido no create.")

    def test_remarcar_tambem_trava(self):
        """Remarcação disputa horário tanto quanto marcação nova — e é
        onde o conflito passa despercebido, porque quem remarca não está
        olhando a agenda inteira."""
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "data_hora": fields.Datetime.now(),
        })
        espiao, chaves = self._capturar_locks()
        with espiao:
            consulta.write({
                "data_hora": fields.Datetime.add(
                    fields.Datetime.now(), hours=3)})
        self.assertTrue(chaves, "Remarcar tem que travar.")

    def test_alterar_campo_irrelevante_nao_trava(self):
        """Travar à toa faria toda edição competir pelo mesmo lock,
        transformando a proteção em gargalo."""
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "data_hora": fields.Datetime.now(),
        })
        espiao, chaves = self._capturar_locks()
        with espiao:
            consulta.write({"queixa_principal": "Dor de cabeça"})
        self.assertFalse(
            chaves, "Editar queixa não disputa horário com ninguém.")

    def test_sem_horario_nao_trava(self):
        """Rascunho sem data não disputa recurso — e travar faria toda
        criação competir pela mesma chave."""
        espiao, chaves = self._capturar_locks()
        with espiao:
            self.Consulta.create({"paciente_id": self.paciente.id,
            "profissional_id": self._gz_profissional().id,
        })
        self.assertFalse(chaves)

    def test_a_validacao_de_conflito_continua_valendo(self):
        """O lock serializa; quem recusa continua sendo o
        `@api.constrains`. As duas coisas são complementares — sem a
        validação, o lock só garantiria que os erros aconteçam em fila.
        """
        from odoo.exceptions import ValidationError
        quando = fields.Datetime.now()
        self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "data_hora": quando,
            "duracao_minutos": 30,
            "estado": "agendada",
        })
        with self.assertRaises(ValidationError):
            self.Consulta.create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.prof.id,
                "data_hora": quando,
                "duracao_minutos": 30,
                "estado": "agendada",
            })
