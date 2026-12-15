# -*- coding: utf-8 -*-
"""RPC do gz_clinica_adesao: nenhum método público chega a `sudo` sem conferência (FP1, item 3 do P1
da Gestão de Contratos — a varredura que o `gz_clinica` tem desde a 1610a, AC7).

No Odoo 19 o `call_kw` (`odoo/service/model.py`, `get_public_method`) só barra método privado
(`_nome` ou `@api.private`, `odoo/orm/decorators.py`) e NÃO confere acesso aos ids. Regra
(decisao_a4 §0-2): método que nenhuma tela nem JS chama → `@api.private`; botão que usa `sudo` →
conferência ANTES do `sudo`. Com a Gestão de Contratos, a recepcionista passa a ser usuário de
PORTAL logado: todo método público daqui fica ao alcance dela por `/web/dataset/call_kw`.

A varredura lê o fonte do módulo (AST, `models/`, `wizard/`): todo método PÚBLICO que chega a
`sudo` — direto, por ajudante (de qualquer modelo do módulo, pelo nome) ou pelos outros jeitos de
virar superusuário (`with_user(SUPERUSER_ID)`, `env(su=True)`, `api.Environment(cr, SUPERUSER_ID…)`)
— tem de estar em `EXCECOES`, com a conferência que vem antes. Método novo assim faz o teste falhar.
Fora, de propósito: `create`/`write`/`unlink` e os demais do ORM (o ORM confere a ACL antes de o
override rodar) e os privados.

Resultado na `n67` (22/10/2026): 18 públicos chegam a superusuário e TODOS conferem antes (lista
abaixo) — nada a corrigir. O teste é a trava para o próximo método (guarda); o detector tem o seu
próprio teste (um módulo de mentira com um público em `sudo` é achado).
"""
import ast
import glob
import os
import tempfile
import textwrap

from odoo.exceptions import AccessError
from odoo.modules.module import get_module_path
from odoo.service.model import get_public_method
from odoo.tests import TransactionCase, tagged

_CHECA = "check_access('write') no pedido ANTES do sudo (a regra por empresa barra a outra unidade)"

#: Públicos que chegam a superusuário e FICAM públicos: botões das telas, com a conferência antes.
EXCECOES = {
    ("gz.clinica.adesao", "action_aprovar"): _CHECA,
    ("gz.clinica.adesao", "action_gz_multa_em_aberto"):
        "botão do gestor (O2D, D5): papel gestor/admin e check_access('read') no pedido ANTES do "
        "sudo; abre o assistente do gz_clinica, que confere de novo",
    ("gz.clinica.adesao", "action_cancelar"): _CHECA + "; o encerramento é `_gz_encerrar`",
    ("gz.clinica.registro.gestor", "action_gz_concluir_transferencia"):
        "botão do gestor (obra 0512): `_gz_exigir_gestor_transferencia` do núcleo e "
        "check_access('read') no registro ANTES do sudo; só LÊ e devolve a ação do assistente do "
        "gz_clinica, que confere de novo na conclusão",
    ("gz.clinica.adesao", "action_gz_aviso_resolvido"): _CHECA,
    ("gz.clinica.adesao", "action_gz_reenviar_nao_entregues"): _CHECA,
    ("gz.clinica.adesao", "action_novo_termo"): _CHECA,
    ("gz.clinica.adesao", "action_gz_confirmar_troca"): _CHECA,
    ("gz.clinica.adesao", "action_gz_confirmar_titular"): _CHECA + "; depois, `action_aprovar`",
    ("gz.clinica.adesao", "gz_capturar_foto"):
        "`_gz_conferir_captura`: check_access('write'), o papel (`_gz_pode_capturar`, H1), o campo "
        "e o estado, antes do sudo; o JS da câmera chama",
    ("gz.clinica.adesao", "action_gz_capturar_conta"): "`_gz_conferir_captura` antes da ação",
    ("gz.clinica.adesao", "action_gz_capturar_documento"): "`_gz_conferir_captura` antes da ação",
    ("gz.clinica.adesao", "action_gz_capturar_verso"): "`_gz_conferir_captura` antes da ação",
    ("gz.clinica.adesao", "action_gz_capturar_selfie"): "`_gz_conferir_captura` antes da ação",
    ("gz.clinica.adesao", "activity_schedule"):
        "o superusuário só com `env.su` já ligado e usuário não interno (o fluxo do servidor); por "
        "RPC `env.su` é sempre falso e o método é o do `mail`, com a ACL de quem chama",
    ("gz.clinica.adesao.dependente", "action_gz_tirar_do_pedido"):
        "check_access('read') na linha e check_access('write') no pedido antes do sudo",
    ("gz.clinica.adesao.dependente", "action_gz_usar_cadastro_existente"):
        "check_access('read') na linha e check_access('write') no pedido antes do sudo; só a "
        "linha em \"Conferir na recepção\" com cadastro sem família ativa (2611a)",
    ("gz.clinica.adesao.pedir.documento", "action_enviar"):
        "botão do assistente; check_access('write') no pedido antes do sudo",
    ("gz.clinica.adesao.recusar", "action_recusar"):
        "botão do assistente; check_access('write') no pedido antes de `_gz_encerrar`",
    ("res.partner", "action_gz_enviar_link_inclusao"):
        "papel da equipe (GRUPOS_EQUIPE), check_access('read') e a unidade entre as ativas, antes "
        "de qualquer sudo (INTA4)",
    ("res.config.settings", "action_gz_adesao_mensagens"):
        "ACL de res.config.settings: só o administrador (base.group_system) abre as Configurações",
}

#: Métodos do ORM: o ORM confere ACL/regra antes de o override rodar.
_ORM = {"create", "write", "unlink", "read", "default_get", "copy", "copy_data", "name_create",
        "web_save", "web_read", "search", "search_read", "search_count", "read_group",
        "fields_get", "get_views", "get_view", "set_values", "get_values", "execute",
        "name_search", "onchange", "init"}


def _modelo(classe):
    nome = herda = None
    for item in classe.body:
        if isinstance(item, ast.Assign) and len(item.targets) == 1 \
                and isinstance(item.targets[0], ast.Name):
            if item.targets[0].id == "_name" and isinstance(item.value, ast.Constant):
                nome = item.value.value
            elif item.targets[0].id == "_inherit":
                try:
                    herda = ast.literal_eval(item.value)
                except ValueError:
                    herda = None
    if nome:
        return nome
    if isinstance(herda, str):
        return herda
    return herda[0] if herda else None


def _eh_superusuario(no):
    """`SUPERUSER_ID`, `odoo.SUPERUSER_ID` ou o número 1."""
    return (isinstance(no, ast.Name) and no.id == "SUPERUSER_ID") or \
        (isinstance(no, ast.Attribute) and no.attr == "SUPERUSER_ID") or \
        (isinstance(no, ast.Constant) and no.value == 1)


def _usa_sudo(funcao):
    for no in ast.walk(funcao):
        if isinstance(no, ast.Attribute) and no.attr == "sudo":
            return True
        if isinstance(no, ast.keyword) and no.arg == "su":
            return True
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) \
                and no.func.attr == "with_user" and no.args and _eh_superusuario(no.args[0]):
            return True
        if isinstance(no, ast.Call) and getattr(no.func, "attr", getattr(no.func, "id", "")) \
                == "Environment" and len(no.args) >= 2 and _eh_superusuario(no.args[1]):
            return True
    return False


def publicos_com_sudo(raiz):
    """{(modelo, método): arquivo} dos públicos de models/ e wizard/ que chegam a superusuário.
    Conservador: a chamada `x.nome()` conta se QUALQUER método `nome` do módulo chega lá."""
    metodos = {}
    for pasta in ("models", "wizard"):
        for arquivo in sorted(glob.glob(os.path.join(raiz, pasta, "*.py"))):
            with open(arquivo, encoding="utf-8") as fonte:
                arvore = ast.parse(fonte.read())
            for classe in arvore.body:
                if not isinstance(classe, ast.ClassDef) or not _modelo(classe):
                    continue
                for funcao in classe.body:
                    if isinstance(funcao, ast.FunctionDef):
                        metodos.setdefault((_modelo(classe), funcao.name), []).append(
                            (os.path.relpath(arquivo, raiz), funcao))
    chega = {chave for chave, defs in metodos.items()
             if chave[1] not in _ORM and any(_usa_sudo(f) for _a, f in defs)}
    mudou = True
    while mudou:
        mudou = False
        nomes = {nome for _m, nome in chega}
        for chave, defs in metodos.items():
            if chave in chega or chave[1] in _ORM:
                continue
            if any(isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute)
                   and no.func.attr in nomes for _a, f in defs for no in ast.walk(f)):
                chega.add(chave)
                mudou = True

    def privado(defs):
        return any(ast.unparse(d).endswith("private") for _a, f in defs for d in f.decorator_list)

    return {chave: defs[0][0] for chave, defs in metodos.items()
            if chave in chega and not chave[1].startswith("_") and not privado(defs)}


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestRpcPrivadoAdesao(TransactionCase):

    def test_varredura_publicos_com_sudo(self):
        """Todo método público do gz_clinica_adesao que chega a `sudo` está em EXCECOES."""
        achados = publicos_com_sudo(get_module_path("gz_clinica_adesao"))
        sem_motivo = sorted("%s.%s (%s)" % (m, n, arq) for (m, n), arq in achados.items()
                            if (m, n) not in EXCECOES)
        self.assertFalse(sem_motivo,
                         "método público chega a sudo sem conferência registrada — torne-o "
                         "@api.private (ou `_nome`) ou confira antes do sudo e justifique em "
                         "EXCECOES:\n  " + "\n  ".join(sem_motivo))
        sobrando = sorted("%s.%s" % chave for chave in EXCECOES if chave not in achados)
        self.assertFalse(sobrando, "EXCECOES desatualizada: %s" % sobrando)

    def test_detector_acha_o_publico_em_sudo(self):
        """O detector pega o público que chega a sudo direto, por ajudante e por
        `with_user(SUPERUSER_ID)`, e deixa de fora o privado e o `@api.private`."""
        fonte = textwrap.dedent('''
            from odoo import SUPERUSER_ID, api, models

            class Falso(models.Model):
                _name = "x.falso"

                def direto(self):
                    return self.sudo().read()

                def por_ajudante(self):
                    return self._ajudante()

                def _ajudante(self):
                    return self.sudo()

                def superusuario(self):
                    return self.with_user(SUPERUSER_ID).read()

                @api.private
                def marcado(self):
                    return self.sudo()

                def limpo(self):
                    return self.read()
        ''')
        with tempfile.TemporaryDirectory() as raiz:
            os.makedirs(os.path.join(raiz, "models"))
            with open(os.path.join(raiz, "models", "falso.py"), "w", encoding="utf-8") as arq:
                arq.write(fonte)
            achados = set(publicos_com_sudo(raiz))
        self.assertEqual(achados, {("x.falso", "direto"), ("x.falso", "por_ajudante"),
                                   ("x.falso", "superusuario")})

    def test_botoes_continuam_publicos(self):
        """Guarda: os botões e o método da câmera continuam chamáveis (o que torna o teste acima a
        conferência real: são públicos e conferem antes)."""
        for modelo, metodo in EXCECOES:
            self.assertTrue(get_public_method(self.env[modelo], metodo), "%s.%s" % (modelo, metodo))

    def test_ganchos_do_p1_sao_privados(self):
        """Os ganchos do P1 (FR0 §7.1) nunca saem por RPC."""
        for metodo in ("_gz_pode_capturar", "_gz_pedido_novo", "_gz_paciente_por_cpf",
                       "_gz_vinculo_titular_do_cpf", "_gz_lembrete_previsto",
                       "_gz_reaplicar_aceite_assinado", "_gz_adesao_do_titular_a_refazer",
                       "_gz_registrar_sem_email"):
            with self.subTest(metodo=metodo):
                self.assertTrue(hasattr(self.env["gz.clinica.adesao"], metodo))
                with self.assertRaises(AccessError):
                    get_public_method(self.env["gz.clinica.adesao"], metodo)
