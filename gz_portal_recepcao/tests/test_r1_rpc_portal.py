# -*- coding: utf-8 -*-
"""A recepcionista é usuário PORTAL com sessão completa: o `/web/dataset/call_kw` está aberto para
ela (parecer 06 §2.1). Com ACL ZERO no grupo, nada do pedido sai pelo RPC — nem a foto em base64 —,
e os métodos novos da área são privados ("cannot be called remotely").

Varredura AST (molde de `gz_clinica/tests/test_rpc_privado.py`): método PÚBLICO dos `models/` e
`wizard/` do módulo que chega a `sudo` tem de estar em `EXCECOES`, com o motivo."""
import ast
import glob
import os

from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, tagged
from odoo.tests.common import JsonRpcException

from .comum import CenarioRecepcao, GRUPO

ACESSO = "odoo.exceptions.AccessError"
#: os modelos do pedido (e vizinhos) que a recepcionista NUNCA lê nem grava por RPC
MODELOS_DO_PEDIDO = ("gz.clinica.adesao", "gz.clinica.adesao.dependente", "gz.clinica.adesao.envio",
                     "gz.contrato", "gz.sign.request", "gz.recepcao.log", "gz.termo.link",
                     "gz.termo.link.log", "crm.lead", "gz.clinica.vinculo.evento",
                     "gz.recepcao.dar.acesso")
#: métodos privados da área: o Python chama, o RPC não
PRIVADOS = (("gz.recepcao.porta", "_gz_ator"), ("gz.recepcao.porta", "_gz_pedido"),
            ("gz.recepcao.consulta", "_gz_lista"), ("gz.recepcao.consulta", "_gz_buscar"),
            ("gz.recepcao.consulta", "_gz_ficha"), ("gz.recepcao.consulta", "_gz_historico"),
            ("gz.recepcao.log", "_gz_registrar"), ("res.users", "_gz_rc_eh_recepcao"),
            ("gz.termo.link", "_gz_historico"))
#: métodos públicos com `sudo` no módulo, e por quê
EXCECOES = {
    ("gz.recepcao.dar.acesso", "action_aplicar"):
        "confere base.group_system ANTES (e o ACL do assistente é só do administrador); o sudo "
        "só conta logins e grava a nota no contato",
    # FR11: os roteiros globais (Html não aceita `config_parameter` no res.config.settings)
    ("res.config.settings", "get_values"):
        "o ACL do res.config.settings é só do administrador (base.group_system); o sudo lê os "
        "dois parâmetros dos roteiros, como o `config_parameter` do Odoo faz",
    ("res.config.settings", "set_values"):
        "idem: só o administrador chega aqui; o sudo grava os dois parâmetros dos roteiros",
    # V4 (conselho V3, BUG-01): a extensão do "Desfazer saída" do núcleo
    ("gz.clinica.paciente.convenio", "gz_desfazer_saida"):
        "@api.private (não sai por RPC; a varredura não lê o decorador); o super() do núcleo "
        "confere gestor/administrador e o check_access antes; o sudo só lê a saída e mexe no "
        "lembrete da cooperativa da área",
}


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1RpcPortal(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()

    def _call_kw(self, modelo, metodo, args=(), kwargs=None):
        return self.make_jsonrpc_request("/web/dataset/call_kw", {
            "model": modelo, "method": metodo, "args": list(args), "kwargs": kwargs or {}})

    def test_pedido_nao_sai_pelo_rpc(self):
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        self._entrar(self.recep[self.u1.id])
        tentativas = [
            ("gz.clinica.adesao", "search_read", [[]], {"fields": ["name"]}),
            ("gz.clinica.adesao", "read", [[pedido.id], ["foto_documento", "t_nome", "cpf"]], {}),
            ("gz.clinica.adesao", "write", [[pedido.id], {"estado": "concluida"}], {}),
            ("gz.clinica.adesao", "action_aprovar", [[pedido.id]], {}),
            ("gz.clinica.adesao", "web_save", [[pedido.id], {"t_nome": "X"}], {"specification": {}}),
            ("ir.attachment", "search_read",
             [[("res_model", "=", "gz.clinica.adesao")]], {"fields": ["datas"]}),
        ]
        tentativas += [(modelo, "search_read", [[]], {"fields": ["id"]})
                       for modelo in MODELOS_DO_PEDIDO]
        for modelo, metodo, args, kwargs in tentativas:
            with self.subTest(modelo=modelo, metodo=metodo):
                with self.assertRaises(JsonRpcException) as erro:
                    self._call_kw(modelo, metodo, args, kwargs)
                self.assertEqual(erro.exception.args[0] if erro.exception.args else "", ACESSO)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "pendente")

    def test_metodos_da_area_sao_privados_por_rpc(self):
        self._entrar(self.recep[self.u1.id])
        for modelo, metodo in PRIVADOS:
            with self.subTest(modelo=modelo, metodo=metodo):
                with self.assertRaises(JsonRpcException) as erro:
                    self._call_kw(modelo, metodo, [[]], {})
                self.assertEqual(erro.exception.args[0], ACESSO)

    def test_grupo_sem_acl_nem_regra_em_modelo_de_negocio(self):
        grupo = self.env.ref(GRUPO)
        acessos = self.env["ir.model.access"].sudo().search([("group_id", "=", grupo.id)])
        self.assertFalse(acessos, acessos.mapped("model_id.model"))
        regras = self.env["ir.rule"].sudo().search([("groups", "in", grupo.ids)])
        self.assertFalse(regras, regras.mapped("name"))
        self.assertEqual(grupo.implied_ids, self.env.ref("base.group_portal"))
        self.assertFalse(grupo.privilege_id)

    def test_varredura_publicos_com_sudo(self):
        raiz = get_module_path("gz_portal_recepcao")
        achados = set()
        for caminho in glob.glob(os.path.join(raiz, "models", "*.py")) + \
                glob.glob(os.path.join(raiz, "wizard", "*.py")):
            arvore = ast.parse(open(caminho, encoding="utf-8").read())
            for classe in [n for n in arvore.body if isinstance(n, ast.ClassDef)]:
                nome_modelo = None
                for item in classe.body:
                    if isinstance(item, ast.Assign) and any(
                            getattr(alvo, "id", "") in ("_name", "_inherit")
                            for alvo in item.targets) and isinstance(item.value, ast.Constant):
                        nome_modelo = nome_modelo or item.value.value
                for funcao in [n for n in classe.body if isinstance(n, ast.FunctionDef)]:
                    if funcao.name.startswith("_") or funcao.name in ("write", "create", "unlink"):
                        continue
                    if "sudo" in ast.dump(funcao):
                        achados.add((nome_modelo, funcao.name))
        self.assertEqual(achados - set(EXCECOES), set(),
                         "método público novo com sudo: torne-o privado ou explique em EXCECOES")
