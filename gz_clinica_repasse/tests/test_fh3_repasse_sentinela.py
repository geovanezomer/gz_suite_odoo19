# -*- coding: utf-8 -*-
"""FH3 (20/10/2026, pacote 2010a): a marca `gz_repasse_item_criando` é a sentinela do servidor.

Achado H2-M2 da auditoria de segurança 2010a (`auditoria_adesao_1610a.md`; reprodutor `aud_h2x`,
`t_11`). A chave que o `create` da linha de procedimento põe para o `write` não refazer o repasse a
cada campo gravado valia com `True`: o médico, mandando-a no contexto da RPC (o `call_kw` aplica o
contexto do cliente aos registros), mudava a quantidade da consulta finalizada sem o repasse
acompanhar. O sentido que paga a mais: 1 → 3 pelo caminho normal (R$ 150) e depois 3 → 1 COM a
chave — o procedimento dizia 1, o repasse continuava R$ 150 e entrava no "Trazer produção".

Agora vale só a sentinela (`gz_clinica/models/gz_marcas.py`, `MARCA`/`gz_marca`): o `create` marca
com ela, e nada que o cliente mande é ela. Guardas: criar a linha numa consulta finalizada gera o
repasse uma vez só (a marca do servidor continua segurando as gravações do `create`); alterar
pelo caminho normal refaz.

Rodar: --test-tags gz_up_fh3
"""
from odoo.tests import tagged

from . import test_repasse_correcoes as _base

#: o que o cliente consegue mandar na chave (JSON/XML-RPC) — nenhum é a sentinela
FORMAS = (True, 1, "1", "True", "true", "<marca do servidor>", "MARCA", [True], {"marca": True},
          1.0)
CHAVE = "gz_repasse_item_criando"


def _so_os_proprios(cls):
    """Reaproveita o cenário de `TestRepasseCorrecoes` sem rodar de novo os testes dele."""
    for base in cls.__mro__[1:]:
        for nome in list(vars(base)):
            if nome.startswith("test") and nome not in vars(cls):
                setattr(cls, nome, None)
    return cls


@_so_os_proprios
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh3")
class TestFH3RepasseItemCriando(_base.TestRepasseCorrecoes):

    def test_a_chave_forjada_nao_segura_o_repasse(self):
        """O médico da consulta finalizada, regra fixa de R$ 50 por unidade, com a chave forjada
        em cada forma: subir 1 → 3 leva o repasse a R$ 150; baixar 3 → 1 o traz a R$ 50; e a linha
        criada com a chave no contexto continua levando o repasse junto."""
        self._regra(valor_fixo=50.0)
        for forma in FORMAS:
            with self.subTest(forma=repr(forma), sentido="subir"):
                item, _original = self._executado()
                item.with_user(self.u_med).with_context(**{CHAVE: forma}).write(
                    {"quantidade": 3.0})
                self.assertEqual(self._viva(item).valor_repasse, 150.0,
                                 "a quantidade subiu e o repasse ficou o de antes")
            with self.subTest(forma=repr(forma), sentido="baixar"):
                item, _original = self._executado()
                item.with_user(self.u_med).write({"quantidade": 3.0})
                self.assertEqual(self._viva(item).valor_repasse, 150.0)
                item.with_user(self.u_med).with_context(**{CHAVE: forma}).write(
                    {"quantidade": 1.0})
                self.assertEqual(item.quantidade, 1.0)
                self.assertEqual(self._viva(item).valor_repasse, 50.0,
                                 "o procedimento diz 1 e o repasse continuou o de 3")
            with self.subTest(forma=repr(forma), sentido="criar_com_a_chave"):
                # o registro que o `create` devolve fica no ambiente de quem chamou: com a chave
                # do cliente, as gravações seguintes também pulavam o repasse
                item = self._item_na_finalizada(**{CHAVE: forma})
                item.write({"quantidade": 3.0})
                self.assertEqual(self._viva(item).valor_repasse, 150.0,
                                 "criada com a chave, a linha deixou de levar o repasse junto")

    def _item_na_finalizada(self, **contexto):
        """A linha acrescentada à consulta já finalizada (o "já que está aqui"), 2 unidades."""
        consulta = self._consulta()
        self._finalizar(consulta)
        return self.Item.with_context(**contexto).create({
            "consulta_id": consulta.id, "procedimento_id": self.proc.id,
            "quantidade": 2.0, "valor_associado": 35.0, "valor_particular": 100.0,
            "valor_beneficio": 65.0, "tipo_valor": "valor_fixo"})

    def test_criar_a_linha_e_alterar_continuam(self):
        """Guarda: a linha acrescentada à consulta já finalizada gera o repasse UMA vez (as
        gravações campo a campo do `create` do `gz_clinica` não o refazem — nenhuma linha
        cancelada no caminho: a marca do servidor continua valendo); e alterar pelo caminho
        normal refaz."""
        self._regra(valor_fixo=50.0)
        item = self._item_na_finalizada()
        self.assertEqual(len(item.gz_repasse_linha_ids), 1,
                         "o create gerou (e refez) mais de uma linha")
        self.assertEqual(self._viva(item).valor_repasse, 100.0)
        item.with_user(self.u_med).write({"quantidade": 3.0})
        self.assertEqual(self._viva(item).valor_repasse, 150.0)
