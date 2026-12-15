# -*- coding: utf-8 -*-
"""RPC do caixa da recepção (AC8, onda a5 — reauditoria 16/10/2026).

A tela do caixa (`static/src/js/caixa.js`) chama por `orm.call` `gz_tela`, `gz_abrir`, `gz_lancar`,
`gz_fechar` e `gz_estornar`: ficam públicos. Por dentro eles gravam com `sudo` (a recepção só LÊ o
caixa pela ACL), e a única conferência era "a empresa do dia está nas empresas do usuário". No
Odoo 19 o `call_kw` não confere ACL nem ids: o portal e qualquer interno da unidade — a secretária
do autoatendimento inclusive — viam o saldo, abriam, lançavam, estornavam e fechavam o caixa por RPC.

Agora, fora de `su`, exigem quem opera o caixa (`gz_clinica_caixa.group_caixa_recepcao`, que a
recepção da clínica implica) e o caixa de uma unidade ATIVA do usuário, ANTES do `sudo`. O
"Contabilizar de novo" (botão do financeiro, `sudo` por dentro) passa a conferir a escrita do dia
antes — o financeiro da unidade A contabilizava o caixa da B.

Vermelhos (falham em `entrega-1610a`): test_tela_so_para_quem_opera_o_caixa,
test_abrir_so_para_quem_opera_o_caixa, test_lancar_estornar_fechar_so_para_quem_opera_o_caixa,
test_contabilizar_confere_a_unidade. Guardas (passam antes e depois):
test_operador_da_unidade_continua, test_operador_de_outra_unidade_continua_bloqueado,
test_metodos_da_tela_continuam_publicos.
"""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError
from odoo.service.model import get_public_method
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_clinica.tests.comum import RelogioDaUnidade

#: Chamados pela tela (`caixa.js`) e pelo botão do formulário: continuam públicos.
DA_TELA = ("gz_tela", "gz_abrir", "gz_lancar", "gz_fechar", "gz_estornar", "action_contabilizar")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac8")
class TestCaixaRpc(RelogioDaUnidade, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.emp_a = env["res.company"].create({"name": "Unidade A Caixa AC8"})
        cls.emp_b = env["res.company"].create({"name": "Unidade B Caixa AC8"})
        # Sem diário: o caixa não sincroniza recebimentos e o fechamento não contabiliza.
        (cls.emp_a | cls.emp_b).write({"gz_caixa_journal_id": False,
                                       "gz_caixa_deposito_journal_id": False})

        def usuario(login, grupos, empresa):
            return new_test_user(env, login=login, groups=grupos, company_id=empresa.id,
                                 company_ids=[(6, 0, empresa.ids)])

        cls.portal = usuario("ac8_cx_portal", "base.group_portal", cls.emp_a)
        cls.interno = usuario("ac8_cx_interno", "base.group_user", cls.emp_a)
        cls.atacantes = [cls.portal, cls.interno]
        # A secretária do autoatendimento (só `group_conferencia`), quando o módulo está instalado.
        if env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False):
            cls.secretaria = usuario("ac8_cx_secretaria",
                                     "base.group_user,gz_clinica_adesao.group_conferencia",
                                     cls.emp_a)
            cls.atacantes.append(cls.secretaria)
        cls.operador_a = usuario("ac8_cx_oper_a",
                                 "base.group_user,gz_clinica_caixa.group_caixa_recepcao",
                                 cls.emp_a)
        cls.operador_b = usuario("ac8_cx_oper_b",
                                 "base.group_user,gz_clinica_caixa.group_caixa_recepcao",
                                 cls.emp_b)
        cls.financeiro_a = usuario("ac8_cx_fin_a", "base.group_user,account.group_account_user",
                                   cls.emp_a)

        cls.Dia = env["gz.caixa.dia"].sudo()
        cls.Mov = env["gz.caixa.movimento"].sudo()
        cls.agua = env.ref("gz_clinica_caixa.categoria_agua")
        cls.entrada = env.ref("gz_clinica_caixa.categoria_entrada_outra")
        hoje = fields.Date.context_today(cls.Dia)
        cls.dia_a = cls.Dia.create({"company_id": cls.emp_a.id, "data": hoje,
                                    "abertura_contado": 100.0})
        cls.dia_b = cls.Dia.create({"company_id": cls.emp_b.id, "data": hoje,
                                    "abertura_contado": 100.0})
        cls.mov_a = cls.Mov.create({"dia_id": cls.dia_a.id, "tipo": "saida",
                                    "categoria_id": cls.agua.id, "valor": 10.0,
                                    "descricao": "galão de água"})

    # ── apoio ──────────────────────────────────────────────────────────────────
    def _rpc(self, usuario, metodo, args=None, kwargs=None, botao=False):
        """Como o navegador chamaria. Devolve ("ok", resultado) ou ("erro", mensagem)."""
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        try:
            resultado = ("ok", self.make_jsonrpc_request(
                "%s/gz.caixa.dia/%s" % (rota, metodo),
                {"model": "gz.caixa.dia", "method": metodo, "args": args or [],
                 "kwargs": kwargs or {}}))
        except JsonRpcException as erro:
            resultado = ("erro", str(erro))
        self.env.invalidate_all()
        return resultado

    def _estado_do_caixa(self):
        self.env.invalidate_all()
        return (self.dia_a.estado, len(self.dia_a.movimento_ids), self.dia_a.saldo_esperado,
                bool(self.mov_a.estornado_por_id))

    # ── vermelhos ──────────────────────────────────────────────────────────────
    def test_tela_so_para_quem_opera_o_caixa(self):
        """Portal, interno sem o grupo e a secretária não leem o saldo nem os lançamentos."""
        situacao = {u.login: self._rpc(u, "gz_tela") for u in self.atacantes}
        vazou = {login: r[1].get("saldo") for login, r in situacao.items() if r[0] == "ok"}
        self.assertFalse(vazou, "a tela do caixa respondeu por RPC: %s" % vazou)

    def test_abrir_so_para_quem_opera_o_caixa(self):
        """Ninguém fora do grupo abre o caixa da unidade (cria o dia em `sudo`)."""
        ontem = fields.Date.context_today(self.Dia) - timedelta(days=1)
        self.dia_a.write({"estado": "fechado", "data": ontem, "fechamento_contado": 90.0})
        situacao = {u.login: self._rpc(u, "gz_abrir", [90.0])[0] for u in self.atacantes}
        abertos = self.Dia.search_count([("company_id", "=", self.emp_a.id),
                                         ("estado", "=", "aberto")])
        self.assertEqual((situacao, abertos),
                         ({u.login: "erro" for u in self.atacantes}, 0))

    def test_lancar_estornar_fechar_so_para_quem_opera_o_caixa(self):
        """Nem lança, nem estorna, nem fecha o caixa da própria unidade por RPC."""
        antes = self._estado_do_caixa()
        situacao = {}
        for u in self.atacantes:
            situacao[(u.login, "lancar")] = self._rpc(
                u, "gz_lancar", [self.dia_a.ids, "entrada", self.entrada.id, 50.0, "ataque"])[0]
            situacao[(u.login, "estornar")] = self._rpc(
                u, "gz_estornar", [self.dia_a.ids, self.mov_a.id, "ataque"])[0]
            situacao[(u.login, "fechar")] = self._rpc(
                u, "gz_fechar", [self.dia_a.ids, 90.0, "ataque"])[0]
        self.assertEqual(set(situacao.values()), {"erro"}, situacao)
        self.assertEqual(self._estado_do_caixa(), antes)

    def test_contabilizar_confere_a_unidade(self):
        """"Contabilizar de novo" (botão do financeiro): só no caixa de uma unidade dele."""
        self.dia_b.write({"estado": "fechado", "contabil_pendente": True,
                          "contabil_motivo": "teste"})
        self.dia_a.write({"estado": "fechado", "contabil_pendente": False})
        Dia = type(self.env["gz.caixa.dia"])
        with patch.object(Dia, "_gz_contabilizar", autospec=True) as contabilizar:
            status, _ = self._rpc(self.financeiro_a, "action_contabilizar", [self.dia_b.ids],
                                  botao=True)
            self.assertEqual((status, contabilizar.call_count), ("erro", 0))
            # Guarda: no caixa da própria unidade, o financeiro contabiliza.
            status, _ = self._rpc(self.financeiro_a, "action_contabilizar", [self.dia_a.ids],
                                  botao=True)
            self.assertEqual((status, contabilizar.call_count), ("ok", 1))

    # ── guardas ────────────────────────────────────────────────────────────────
    def test_operador_da_unidade_continua(self):
        """Quem opera o caixa da unidade vê a tela, lança, estorna e fecha como antes."""
        status, tela = self._rpc(self.operador_a, "gz_tela")
        self.assertEqual((status, tela["estado"], tela["dia_id"]), ("ok", "aberto", self.dia_a.id))
        status, mov_id = self._rpc(self.operador_a, "gz_lancar",
                                   [self.dia_a.ids, "entrada", self.entrada.id, 50.0, "troco"])
        self.assertEqual(status, "ok", mov_id)
        status, estorno = self._rpc(self.operador_a, "gz_estornar",
                                    [self.dia_a.ids, self.mov_a.id, "lançado errado"])
        self.assertEqual(status, "ok", estorno)
        self.env.invalidate_all()
        self.assertEqual(self.dia_a.saldo_esperado, 150.0)
        status, resultado = self._rpc(self.operador_a, "gz_fechar", [self.dia_a.ids, 150.0])
        self.assertEqual(status, "ok", resultado)
        self.env.invalidate_all()
        self.assertEqual(self.dia_a.estado, "fechado")

    def test_operador_abre_o_caixa_da_unidade(self):
        """Guarda: o operador abre o dia da própria unidade."""
        ontem = fields.Date.context_today(self.Dia) - timedelta(days=1)
        self.dia_a.write({"estado": "fechado", "data": ontem, "fechamento_contado": 90.0})
        status, dia_id = self._rpc(self.operador_a, "gz_abrir", [90.0])
        self.assertEqual(status, "ok", dia_id)
        self.assertEqual(self.Dia.browse(dia_id).company_id, self.emp_a)

    def test_operador_de_outra_unidade_continua_bloqueado(self):
        """O operador da B não mexe no caixa da A — nem forjando a empresa no contexto."""
        antes = self._estado_do_caixa()
        for kwargs in ({}, {"context": {"allowed_company_ids": self.emp_a.ids}}):
            for metodo, args in (("gz_lancar", [self.dia_a.ids, "entrada", self.entrada.id, 5.0,
                                                "ataque"]),
                                 ("gz_estornar", [self.dia_a.ids, self.mov_a.id, "ataque"]),
                                 ("gz_fechar", [self.dia_a.ids, 90.0, "ataque"])):
                status, _ = self._rpc(self.operador_b, metodo, args, dict(kwargs))
                self.assertEqual(status, "erro", (metodo, kwargs))
        status, _ = self._rpc(self.operador_b, "gz_tela",
                              kwargs={"context": {"allowed_company_ids": self.emp_a.ids}})
        self.assertEqual(status, "erro")
        self.assertEqual(self._estado_do_caixa(), antes)

    def test_metodos_da_tela_continuam_publicos(self):
        """A tela chama estes métodos por `orm.call`: privatizar quebraria o caixa."""
        Dia = self.env["gz.caixa.dia"]
        for metodo in DA_TELA:
            try:
                get_public_method(Dia, metodo)
            except AccessError:
                self.fail("%s ficou privado; a tela do caixa o chama por RPC" % metodo)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta5")
class TestCaixaRecepcaoInta5(TestCaixaRpc):
    """INTA5 (16/10/2026): o clique da recepção da CLÍNICA no caixa — o `orm.call` que a tela
    (`caixa.js`) faz ao abrir, como usuário com `gz_clinica.group_recepcao` (que implica o caixa),
    e não só com o grupo do caixa direto. Guarda: a trava nova não pode tirar a recepção do caixa."""

    # Só o teste desta classe: os da base já rodam com a etiqueta da AC8 (None = fora do loader).
    test_tela_so_para_quem_opera_o_caixa = None

    test_abrir_so_para_quem_opera_o_caixa = None

    test_lancar_estornar_fechar_so_para_quem_opera_o_caixa = None

    test_contabilizar_confere_a_unidade = None

    test_operador_da_unidade_continua = None

    test_operador_abre_o_caixa_da_unidade = None

    test_operador_de_outra_unidade_continua_bloqueado = None

    test_metodos_da_tela_continuam_publicos = None

    def test_recepcao_da_clinica_abre_a_tela_e_lanca(self):
        recepcao = new_test_user(self.env, login="inta5_cx_recepcao",
                                 groups="base.group_user,gz_clinica.group_recepcao",
                                 company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)])
        self.assertTrue(recepcao.has_group("gz_clinica_caixa.group_caixa_recepcao"),
                        "a recepção da clínica implica o caixa")
        status, tela = self._rpc(recepcao, "gz_tela")
        self.assertEqual((status, tela["estado"], tela["dia_id"]), ("ok", "aberto", self.dia_a.id))
        status, mov_id = self._rpc(recepcao, "gz_lancar",
                                   [self.dia_a.ids, "entrada", self.entrada.id, 20.0, "troco"])
        self.assertEqual(status, "ok", mov_id)
        self.assertEqual(self.Mov.browse(mov_id).dia_id, self.dia_a)
