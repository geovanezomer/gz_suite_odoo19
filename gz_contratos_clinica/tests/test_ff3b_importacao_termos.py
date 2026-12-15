# -*- coding: utf-8 -*-
"""FF3B (19/10/2026, entrega 1910b): a importação do ADMINISTRADOR DO SISTEMA não manda termos.

A FF3 fez as marcas de `_gz_termos_ignorar` valerem só em `sudo` — e a importação pela tela
(`import_file`, posta pelo `base_import` com o usuário que importa, sem `sudo`) passou a gerar e
enviar os termos. Decisão do coordenador (`decisao_f3b.md`): uma carga do administrador mandaria
um termo a cada família de uma vez, e mensagem enviada não se desfaz. Então `import_file` vale
também para quem é `base.group_system` (o mesmo que pode desligar os termos nas Configurações). As
outras marcas continuam só em `sudo`; recepção e gestor com `import_file` — pela importação ou
forjado por RPC (o `call_kw` faz `records.with_context(context)`, sem `sudo`) — continuam gerando
o termo. Rodar: --test-tags gz_up_ff3b

Correção 2 da obra 0512 (Q63, D3 da obra ARQ): a importação de FAMÍLIA passou a ser recusada para
todos (o administrador também) — os testes da carga agora afirmam a recusa; a guarda do
`import_file` forjado numa gravação comum continua.
"""
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from .test_termos import _ligar_termos

MAE, PAI = "Maria Aparecida Souza", "José Carlos Souza"
CAMPOS_TITULAR = ["paciente_id/.id", "convenio_id/.id", "numero_identificacao"]
CAMPOS_DEPENDENTE = CAMPOS_TITULAR + ["tipo_titularidade", "titular_id/.id"]


@tagged("post_install", "-at_install", "gz_termos", "gz_up_ff3b")
class TestFF3bImportacaoDosTermos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        # Termo de exclusão também automático aqui (o padrão é desligado), para medir a saída.
        cls.env["ir.config_parameter"].sudo().set_param("gz_termos.exclusao_auto", "True")
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (importação ff3b)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano importação ff3b", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 50, "trocas_periodo_meses": 12,
            "quarentena_reinclusao_dias": 0})
        grupos_gestor = "base.group_user,gz_clinica.group_gestor,base.group_partner_manager"
        # O administrador do sistema da clínica: o gestor com "Administrador" (base.group_system).
        cls.admin = new_test_user(cls.env, login="ff3b_admin_termos",
                                  groups=grupos_gestor + ",base.group_system")
        cls.gestor = new_test_user(cls.env, login="ff3b_gestor_termos", groups=grupos_gestor)
        cls.recepcao = new_test_user(cls.env, login="ff3b_recepcao_termos",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.n = 0

    # ── apoio ───────────────────────────────────────────────────────────
    def _pessoa(self, rotulo, dependente=False):
        type(self).n += 1
        extra = {"gz_nome_mae": MAE, "gz_nome_pai": PAI} if dependente else {}
        return self._gz_paciente("%s FF3B %02d" % (rotulo, self.n),
                                 email="p%02d@importacao-ff3b.test" % self.n, **extra)

    def _uc(self):
        return "UC-IFF3B-%02d" % self.n

    def _tipo(self, evento):
        return self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)

    def _termos_do_titular(self, v_tit, *eventos):
        return self.Contrato.search([("tipo_id", "in", [self._tipo(e).id for e in eventos]),
                                     ("vinculo_id", "=", v_tit.id)])

    def _termos_do_dependente(self, dep, *eventos):
        return self.Contrato.search([("tipo_id", "in", [self._tipo(e).id for e in eventos]),
                                     ("dependente_vinculo_ids", "in", dep.ids)])

    def _carga(self, usuario, campos, linhas):
        """`load` com `import_file` — o que o `base_import` chama com o usuário que importa."""
        return self.Vinculo.with_user(usuario).with_context(import_file=True).load(campos, linhas)

    def _familia_pelo_modelo(self, usuario):
        """A família gravada pelo modelo (o `create` de sempre), como o usuário."""
        titular, dependente = self._pessoa("Titular"), self._pessoa("Dependente", True)
        uc = self._uc()
        Vinculo = self.Vinculo.with_user(usuario)
        v_tit = Vinculo.create({"paciente_id": titular.id, "convenio_id": self.convenio.id,
                                "numero_identificacao": uc})
        dep = Vinculo.create({"paciente_id": dependente.id, "convenio_id": self.convenio.id,
                              "numero_identificacao": uc, "tipo_titularidade": "dependente",
                              "titular_id": titular.id})
        self.assertTrue(v_tit.ativo and dep.ativo)
        return v_tit, dep

    def _importar_pela_tela(self, usuario):
        """A importação de verdade: `base_import.import.execute_import` com uma planilha CSV."""
        titular = self._pessoa("Titular Tela")
        uc = self._uc()
        planilha = "Paciente,Convenio,UC\n%s,%s,%s\n" % (titular.id, self.convenio.id, uc)
        importacao = self.env["base_import.import"].with_user(usuario).create({
            "res_model": self.Vinculo._name, "file": planilha.encode(),
            "file_type": "text/csv", "file_name": "vinculos.csv"})
        resultado = importacao.execute_import(
            CAMPOS_TITULAR, ["Paciente", "Convenio", "UC"],
            {"quoting": '"', "separator": ",", "has_headers": True, "encoding": "utf-8"})
        return titular, resultado

    # ── Correção 2 da obra 0512 (Q63, D3): a importação de família é recusada para TODOS ──
    # (antes, FF3b: a do administrador passava sem termo; a dos outros gerava o termo)
    def test_importacao_de_familia_recusada_para_todos(self):
        for usuario in (self.admin, self.gestor, self.recepcao):
            with self.subTest(usuario=usuario.login), self.env.cr.savepoint():
                titular = self._pessoa("Titular Carga")
                resultado = self._carga(usuario, CAMPOS_TITULAR,
                                        [[str(titular.id), str(self.convenio.id), self._uc()]])
                self.assertFalse(resultado["ids"])
                self.assertIn("não se importam por planilha",
                              resultado["messages"][0]["message"])
                self.assertFalse(self.Vinculo.search([("paciente_id", "=", titular.id)]))
                # a saída pela carga também não (o "ativo" é dado de família)
                v_tit, dep = self._familia_pelo_modelo(usuario)
                resultado = self._carga(usuario, [".id", "ativo"], [[str(dep.id), "False"]])
                self.assertFalse(resultado["ids"])
                self.assertTrue(dep.ativo)
                self.assertFalse(self._termos_do_dependente(dep, "exclusao"))

    def test_importacao_pela_tela_recusada(self):
        for usuario in (self.admin, self.gestor):
            with self.subTest(usuario=usuario.login), self.env.cr.savepoint():
                titular, resultado = self._importar_pela_tela(usuario)
                self.assertFalse(resultado.get("ids"))
                self.assertIn("não se importam por planilha", " ".join(
                    m["message"] for m in resultado.get("messages") or []))
                self.assertFalse(self.Vinculo.search([("paciente_id", "=", titular.id)]))

    # ── guardas: `import_file` forjado numa gravação comum continua gerando o termo ──────
    def test_recepcao_e_gestor_com_import_file_geram_o_termo(self):
        for usuario in (self.recepcao, self.gestor):
            with self.subTest(usuario=usuario.login), self.env.cr.savepoint():
                v_tit, dep = self._familia_pelo_modelo(usuario)
                self.assertEqual(len(self._termos_do_titular(v_tit, "adesao")), 1)
                self.assertTrue(self._termos_do_dependente(dep, "adesao", "inclusao"),
                                "a inclusão entra no termo da família")
                # `import_file` forjado por RPC numa gravação comum: o termo sai.
                dep.with_user(usuario).with_context(import_file=True).write({"ativo": False})
                self.assertEqual(len(self._termos_do_dependente(dep, "exclusao")), 1)
                v_tit.with_user(usuario).with_context(import_file=True).write({"ativo": False})
                self.assertEqual(len(self._termos_do_titular(v_tit, "cancelamento")), 1)

    def test_administrador_fora_da_importacao_gera_o_termo(self):
        """Para o administrador, só `import_file` mudou: sem ele — ou com outra marca, que só
        vale em `sudo` — a inclusão e a saída geram o termo como para qualquer pessoa."""
        for contexto in ({}, {"gz_transferencia": True}, {"gz_termos_desligados": True},
                         {"install_mode": True}, {"gz_termo_cascata": True}):
            with self.subTest(contexto=contexto), self.env.cr.savepoint():
                titular = self._pessoa("Titular Admin")
                Vinculo = self.Vinculo.with_user(self.admin).with_context(**contexto)
                v_tit = Vinculo.create({"paciente_id": titular.id,
                                        "convenio_id": self.convenio.id,
                                        "numero_identificacao": self._uc()})
                self.assertEqual(len(self._termos_do_titular(v_tit, "adesao")), 1)
                v_tit.write({"ativo": False})
                self.assertEqual(len(self._termos_do_titular(v_tit, "cancelamento")), 1)
