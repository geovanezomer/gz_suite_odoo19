# -*- coding: utf-8 -*-
"""FH3 (20/10/2026, pacote 2010a): a marca `gz_producao_clinica` é a sentinela do servidor.

Achado H2-B3 da auditoria de segurança 2010a (`auditoria_adesao_1610a.md`; reprodutor `aud_h2x`,
`t_12`). O acréscimo "Produção da clínica" só nasce e só muda de valor pelo botão "Trazer
produção", que grava com a chave `gz_producao_clinica`. A chave valia com `True`: o analista do RH
(`hr.group_hr_user`), mandando-a no contexto da RPC, digitava uma produção sem linha nenhuma por
trás e mudava o valor da trazida de R$ 30 para R$ 1000 — perdia-se a garantia de que a produção é
a soma das linhas.

Agora vale só a sentinela (`gz_clinica/models/gz_marcas.py`; o `gz_clinica` vem pela dependência do
`gz_clinica_repasse`). Guardas: o botão continua trazendo e atualizando a produção; a descrição
segue editável.

Rodar: --test-tags gz_up_fh3
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import tagged

from . import test_repasse_rh as _base

#: o que o cliente consegue mandar na chave (JSON/XML-RPC) — nenhum é a sentinela
FORMAS = (True, 1, "1", "True", "true", "<marca do servidor>", "MARCA", [True], {"marca": True},
          1.0)
CHAVE = "gz_producao_clinica"
#: a recusa do acréscimo digitado (`_gz_recusar_producao_manual`)
RECUSA = "entra pelo botão"


def _so_os_proprios(cls):
    """Reaproveita o cenário de `TestRepasseRh` sem rodar de novo os testes dele."""
    for base in cls.__mro__[1:]:
        for nome in list(vars(base)):
            if nome.startswith("test") and nome not in vars(cls):
                setattr(cls, nome, None)
    return cls


@_so_os_proprios
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh3")
class TestFH3ProducaoClinica(_base.TestRepasseRh):

    def test_a_chave_forjada_nao_digita_nem_muda_a_producao(self):
        """O analista do RH com a chave forjada em cada forma: digitar a produção (pelo repasse
        e direto no acréscimo) e mudar o valor da trazida são recusados."""
        self._linha()
        trazido = self._repasse()
        trazido.with_user(self.u_rh).action_gz_trazer_producao()
        producao = self._producao(trazido)
        self.assertEqual(producao.valor, 30.0)
        for n, forma in enumerate(FORMAS):
            rh = {CHAVE: forma}
            # um mês por tentativa: a produção de uma não esbarra na trava da outra
            mes = date(2027, 1 + n, 1)
            with self.subTest(forma=repr(forma), op="digitar_pelo_repasse"):
                rep = self._repasse(competencia=mes)
                with self.assertRaisesRegex(UserError, RECUSA):
                    rep.with_user(self.u_rh).with_context(**rh).write({"acrescimo_ids": [
                        (0, 0, {"tipo": "producao_clinica", "valor": 99.0})]})
                self.assertFalse(self._producao(rep))
            with self.subTest(forma=repr(forma), op="digitar_no_acrescimo"):
                rep = self._repasse(competencia=date(2028, 1 + n, 1))
                with self.assertRaisesRegex(UserError, RECUSA):
                    self.Acrescimo.with_user(self.u_rh).with_context(**rh).create({
                        "repasse_id": rep.id, "tipo": "producao_clinica", "valor": 99.0})
                self.assertFalse(self._producao(rep))
            with self.subTest(forma=repr(forma), op="mudar_o_valor"):
                with self.assertRaisesRegex(UserError, RECUSA):
                    producao.with_user(self.u_rh).with_context(**rh).write({"valor": 1000.0})
                self.assertEqual(producao.valor, 30.0)

    def test_o_botao_continua_trazendo_e_atualizando(self):
        """Guarda: o "Trazer produção" cria o acréscimo e, com linha nova, atualiza o valor (as
        duas gravações com a marca do servidor); a descrição segue editável à mão."""
        self._linha()
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        producao = self._producao(rep)
        self.assertEqual(producao.valor, 30.0)
        self._linha(valor=12.5)
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(self._producao(rep), producao)
        self.assertEqual(producao.valor, 42.5)
        self.assertEqual(rep.gz_producao_linhas, 2)
        producao.with_user(self.u_rh).write({"descricao": "Produção de setembro"})
        self.assertEqual(producao.descricao, "Produção de setembro")
