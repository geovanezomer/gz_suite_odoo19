# -*- coding: utf-8 -*-
"""RPC do gz_clinica: nenhum método público chega a `sudo` sem conferência (AC7, onda a5).

Reauditoria de 16/10/2026, achado R1: `res.partner.gz_serie_sinais_vitais` era público e lia a
triagem em `sudo` — o portal, a secretária do autoatendimento e um interno sem papel recebiam peso e
pressão de um paciente de OUTRA unidade passando o id por `/web/dataset/call_kw`.

No Odoo 19 o `call_kw` (`odoo/service/model.py`, `get_public_method`) só barra método privado
(`_nome` ou `@api.private`, `odoo/orm/decorators.py`) e NÃO confere acesso aos ids. Regra
(decisao_a4 §0-2): método que nenhuma tela nem JS chama → `@api.private` (controller, API, MCP e
outros modelos continuam chamando em Python); botão que usa `sudo` → conferência ANTES do `sudo`.

A varredura (`test_varredura_publicos_com_sudo`) lê o fonte do módulo (AST): todo método PÚBLICO de
`models/` e `wizard/` que chega a `sudo` — direto ou por ajudante do mesmo modelo ou de
`self.env["modelo"]` — tem de estar em `EXCECOES`, com o motivo. Método novo assim faz o teste falhar.
Fora da varredura, de propósito: `create`/`write`/`unlink` e os demais do ORM (o ORM confere a ACL
antes de o override rodar) e os métodos privados.

Vermelhos (falham em `entrega-1610a`): test_sinais_vitais_nao_saem_por_rpc,
test_ajudantes_sao_privados_por_rpc, test_ajudantes_sao_privados, test_varredura_publicos_com_sudo.
Guardas (passam antes e depois): o Python continua chamando os privados; os botões e o calendário
continuam públicos; os botões conferem papel e unidade.
"""
import ast
import glob
import os

from odoo.exceptions import AccessError
from odoo.modules.module import get_module_path
from odoo.service.model import get_public_method
from odoo.tests import HttpCase, new_test_user, tagged

PRIVADO = "cannot be called remotely"
ACESSO = "odoo.exceptions.AccessError"

#: Métodos que só o Python chama (controllers do portal, da API e do totem, a extensão da recepção,
#: o MCP, assistentes, rotinas e outros modelos) — conferido por `grep` em views, static, data,
#: controllers e testes da suíte inteira. Por RPC: "Private methods ... cannot be called remotely".
PRIVADOS = [
    # R1 e prontuário
    ("res.partner", "gz_serie_sinais_vitais"),
    ("gz.clinica.acesso.log", "gz_registrar"),
    ("gz.clinica.consulta", "gz_abrir_prontuario"),
    # aplicativo / API v1 (o controller confere o token antes)
    ("gz.clinica.paciente.acesso", "gz_solicitar_codigo"),
    ("gz.clinica.paciente.acesso", "gz_validar_codigo"),
    ("gz.clinica.paciente.acesso", "gz_paciente_do_token"),
    ("gz.clinica.paciente.acesso", "gz_sessao_do_token"),
    ("gz.clinica.api.auditoria", "gz_registrar"),
    ("gz.clinica.api.idempotencia", "gz_buscar"),
    ("gz.clinica.api.idempotencia", "gz_gravar"),
    # portal do paciente (`portal_autonomia`, check-in)
    ("res.partner", "gz_portal_atualizar"),
    # C9 (O2E): o "tirar dependente" do portal virou PEDIDO (o antigo `gz_portal_desvincular_
    # dependente` saiu); o pedido, a lista dos pedidos e o estorno também não são RPC
    ("res.partner", "gz_portal_pedir_exclusao"),
    ("res.partner", "_gz_portal_exclusoes_pendentes"),
    ("res.partner", "_gz_portal_exclusao_registrar"),
    ("res.partner", "_gz_portal_estornar_indicacoes"),
    ("gz.clinica.consulta", "gz_portal_agendar"),
    ("gz.clinica.consulta", "gz_portal_reagendar"),
    ("gz.clinica.consulta", "gz_portal_cancelar"),
    ("gz.clinica.consulta", "gz_portal_confirmar_presenca"),
    ("gz.clinica.consulta", "gz_portal_fazer_checkin"),
    # agenda
    ("gz.clinica.consulta", "gz_cancelar"),
    ("gz.clinica.consulta", "gz_remarcar"),
    ("gz.clinica.consulta", "gz_horarios_disponiveis"),
    ("gz.clinica.consulta", "gz_proximos_horarios"),
    ("gz.clinica.consulta", "gz_capacidade_minutos"),
    ("gz.clinica.consulta", "gz_links_agenda"),
    ("gz.clinica.consulta", "action_iniciar_triagem"),
    ("gz.clinica.consulta", "action_confirmar_cancelamento"),
    ("hr.employee", "gz_horarios_livres"),
    ("gz.clinica.fechamento", "gz_fechado_em"),
    ("gz.clinica.fechamento", "gz_dias_fechados"),
    ("gz.clinica.fila", "gz_posicao_na_fila"),
    ("gz.clinica.profissional.ausencia", "conflita_com"),
    # convênio, família, preço, plano
    ("gz.clinica.convenio.coparticipacao", "gz_preco_para"),
    ("gz.clinica.paciente.convenio", "gz_familia_do_titular"),
    ("gz.clinica.paciente.convenio", "gz_mensalidade_da_familia"),
    ("gz.clinica.plano.comercial", "gz_vigente"),
    ("gz.clinica.reajuste", "gz_janela_sem_multa"),
    ("gz.clinica.uc", "action_gz_baixar_modelo"),     # ação de servidor (Python), não botão
    ("gz.clinica.uc.competencia", "gz_registrar"),
    ("gz.clinica.cidade", "gz_localizar"),
    # pontos, voucher, clube
    ("res.partner", "gz_creditar_pontos"),
    ("res.partner", "action_gz_gerar_codigo"),         # só os controllers do portal e da adesão
    ("gz.clinica.indicacao", "gz_marcar_atendida"),
    ("gz.clinica.resgate", "gz_resgatar"),
    ("gz.clinica.resgate", "gz_aplicar_codigo"),
    ("gz.clinica.recompensa", "gz_disponivel_para"),
    ("gz.clinica.parceiro.desconto", "gz_vigentes"),
    ("gz.clinica.sorteio", "gz_do_associado"),
    ("gz.clinica.sorteio", "gz_numero_do_associado"),
    # documentos públicos (QWeb e o assistente de publicação)
    ("website.page", "gz_documento_tipo"),
    ("website.page", "gz_revisao_vigente"),
    ("website.page", "gz_revisao_futura"),
    ("website.page", "gz_publicar_revisao"),
]

_PAPEL_E_CONSULTA = ("botão com @exige_papel (antes de tudo); estado lido e gravado sem sudo — "
                     "regras multiempresa e do profissional da consulta — antes do sudo da fila "
                     "e do chatter")

_CONTATO_GESTOR = ("botão do assistente (ACL: gestor e administrador); _gz_exigir_papel admin e "
                   "check_access('read') no contato (regras multiempresa) ANTES do sudo da troca (obra "
                   "0811, N1a)")

#: Públicos que chegam a `sudo` e FICAM públicos: botões das telas, com a conferência antes.
EXCECOES = {
    ("gz.clinica.convenio.remessa.linha", "action_gz_marcar_resolvida"):
        "botão \"Resolvida\" da divergência da remessa (correção 1 da obra 0512, REV-1): confere "
        "o papel recepção/administrador e o check_access('read') (a regra por unidade) ANTES de "
        "gravar só o campo `resolvida` em sudo (a ACL da recepção é de leitura)",
    ("gz.clinica.consulta", "action_fazer_checkin"): _PAPEL_E_CONSULTA,
    ("gz.clinica.multa.aberta.wizard", "action_confirmar"):
        "botão do assistente (O2D, D5): `gz_resolver_multa_em_aberto` confere o papel gestor/admin "
        "e o check_access('read') de cada contrato encerrado ANTES de gravar em sudo",
    ("gz.clinica.consulta", "action_chamar_para_triagem"): _PAPEL_E_CONSULTA,
    ("gz.clinica.consulta", "action_iniciar_triagem_e_abrir"): _PAPEL_E_CONSULTA,
    ("gz.clinica.consulta", "action_concluir_triagem"): _PAPEL_E_CONSULTA,
    ("gz.clinica.consulta", "action_chamar_paciente"): _PAPEL_E_CONSULTA,
    ("gz.clinica.consulta", "action_chamar_e_abrir"): _PAPEL_E_CONSULTA,
    ("gz.clinica.consulta", "action_finalizar_atendimento"): _PAPEL_E_CONSULTA,
    ("gz.clinica.consulta", "action_voltar_etapa"): _PAPEL_E_CONSULTA,
    ("gz.clinica.indicacao", "action_cancelar"):
        "botão; @exige_papel recepção/admin e leitura da indicação sem sudo antes do estorno",
    ("gz.clinica.resgate", "action_cancelar"):
        "botão; papel recepção/admin conferido ANTES de desfazer o desconto em sudo "
        "(voucher_desconto.py — antes a conferência vinha só no super, depois do sudo)",
    ("gz.clinica.solicitacao.cadastro", "action_aprovar"):
        "botão; _gz_exigir_papel recepção/admin e leitura da solicitação sem sudo antes; a "
        "filiação do dependente que entra, no ambiente de quem aprova, antes do sudo (FF3, F2-B3)",
    # O2B (obra 2011, onda 2): a transferência de titularidade
    ("gz.clinica.contrato.transferir.wizard", "action_enviar_gestor"):
        "botão; _gz_preparar confere o papel recepção/admin e (fora do sudo) check_access('read') "
        "nos dois vínculos, mais a conferência da transferência, ANTES de gravar o pedido em sudo",
    ("gz.clinica.transferencia", "action_gz_recusar"):
        "botão; _gz_exigir_decisor (gestor ou administrador, env.su não conta) e "
        "check_access('write') no pedido ANTES de gravar a decisão em sudo",
    ("gz.clinica.sorteio", "action_abrir"):
        "botão; check_access('write') no sorteio ANTES de gerar os números em sudo "
        "(o portal e a recepção só leem sorteio)",
    ("gz.clinica.reajuste", "action_programar"):
        "botão; o estado é gravado sem sudo (ACL: só Configuração escreve) antes do comunicado",
    ("gz.clinica.prescricao.template", "action_gz_tornar_pessoal"):
        "botão; sudo só para achar o funcionário do PRÓPRIO usuário (env.uid); a escrita é sem sudo",
    ("res.partner", "action_gz_imprimir_prontuario"):
        "botão; exige grupo da equipe (GRUPOS_PRONTUARIO) antes do log em sudo",
    ("gz.clinica.voucher.wizard", "action_aplicar"):
        "botão do assistente (ACL: recepção e gestor); gz_aplicar_codigo confere família e estado",
    ("gz.clinica.consulta.reabrir.wizard", "action_confirmar"):
        "botão do assistente (ACL: gestor e administrador); a consulta é lida sem sudo",
    ("gz.clinica.perfil.acesso.wizard", "action_aplicar"):
        "botão do assistente (ACL: gestor e administrador)",
    # Obra 0811 (N1a): o "Atualizar contato" do backend e o falecimento
    ("gz.clinica.contato.wizard", "action_enviar"): _CONTATO_GESTOR,
    ("gz.clinica.contato.wizard", "action_ver"): _CONTATO_GESTOR,
    ("gz.clinica.contato.wizard", "action_reenviar"): _CONTATO_GESTOR,
    ("gz.clinica.contato.wizard", "action_cancelar_troca"): _CONTATO_GESTOR,
    # Conselho V3 (BUG-02): o gestor tira o celular (`_gz_tirar_celular` confere o gestor de novo)
    ("gz.clinica.contato.wizard", "action_tirar"): _CONTATO_GESTOR,
    ("res.partner", "action_gz_confirmar_falecimento"):
        "botão; check_access('read') no contato (regras multiempresa) e o papel de "
        "gestor/administrador ANTES do sudo",
    ("res.partner", "action_gz_falecimento_nao_confirmado"):
        "botão; check_access('read') no contato (regras multiempresa) e o papel de "
        "gestor/administrador ANTES do sudo",
}

#: Métodos do ORM: o ORM confere ACL/regra antes de o override rodar.
_ORM = {"create", "write", "unlink", "read", "default_get", "copy", "copy_data", "name_create",
        "web_save", "web_read", "search", "search_read", "search_count", "read_group",
        "fields_get", "get_views", "set_values", "get_values", "execute", "name_search", "onchange"}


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


def _usa_sudo(funcao):
    for no in ast.walk(funcao):
        if isinstance(no, ast.Attribute) and no.attr == "sudo":
            return True
        if isinstance(no, ast.keyword) and no.arg == "su":
            return True
    return False


def _modelo_do_alvo(no):
    """`self.env["x.y"]` (com sudo/with_* no meio) → "x.y"; senão None (o próprio modelo)."""
    while True:
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute):
            no = no.func.value
        elif isinstance(no, ast.Subscript) and isinstance(no.value, ast.Attribute) \
                and no.value.attr == "env":
            return no.slice.value if isinstance(no.slice, ast.Constant) else None
        else:
            return None


def _chamadas(funcao, modelo):
    return {(_modelo_do_alvo(no.func.value) or modelo, no.func.attr)
            for no in ast.walk(funcao)
            if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute)}


def publicos_com_sudo(raiz):
    """{(modelo, método): arquivo} dos públicos de models/ e wizard/ que chegam a sudo."""
    metodos = {}
    for pasta in ("models", "wizard"):
        for arquivo in sorted(glob.glob(os.path.join(raiz, pasta, "*.py"))):
            with open(arquivo, encoding="utf-8") as fonte:
                arvore = ast.parse(fonte.read())
            for classe in arvore.body:
                if not isinstance(classe, ast.ClassDef) or not _modelo(classe):
                    continue
                modelo = _modelo(classe)
                for funcao in classe.body:
                    if isinstance(funcao, ast.FunctionDef):
                        metodos.setdefault((modelo, funcao.name), []).append(
                            (os.path.relpath(arquivo, raiz), funcao))
    chega = {chave for chave, defs in metodos.items()
             if chave[1] not in _ORM and any(_usa_sudo(f) for _a, f in defs)}
    mudou = True
    while mudou:
        mudou = False
        for chave, defs in metodos.items():
            if chave in chega or chave[1] in _ORM:
                continue
            if any(alvo in chega for _a, f in defs for alvo in _chamadas(f, chave[0])):
                chega.add(chave)
                mudou = True

    def privado(defs):
        return any(ast.unparse(d).endswith("private") for _a, f in defs for d in f.decorator_list)

    return {chave: defs[0][0] for chave, defs in metodos.items()
            if chave in chega and not chave[1].startswith("_") and not privado(defs)}


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac7")
class TestRpcPrivadoClinica(HttpCase):
    """Testes da tarefa AC7 (onda a5): o RPC público em `sudo` do `gz_clinica`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # O registro de RPC do gz_mcp abre cursor de escrita dentro de rota "readonly"
        # (ver test_isolamento_acesso).
        cls.set_registry_readonly_mode(False)
        env = cls.env
        cls.unidade_a = env.company
        cls.unidade_b = env["res.company"].create({"name": "Unidade B (AC7)"})
        so_a = {"company_id": cls.unidade_a.id, "company_ids": [(6, 0, cls.unidade_a.ids)]}
        cls.portal = new_test_user(env, login="ac7_portal", groups="base.group_portal")
        cls.interno = new_test_user(env, login="ac7_interno", groups="base.group_user", **so_a)
        # A secretária do autoatendimento (gz_clinica_adesao) é, para o gz_clinica, um interno
        # sem papel da clínica; com o grupo dela quando o módulo está instalado.
        conferencia = env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False)
        cls.secretaria = new_test_user(
            env, login="ac7_secretaria_a",
            groups="base.group_user" + (",gz_clinica_adesao.group_conferencia" if conferencia else ""),
            **so_a)
        cls.recepcao_a = new_test_user(
            env, login="ac7_recepcao_a", groups="base.group_user,gz_clinica.group_recepcao", **so_a)

        # Paciente atendido na unidade B, com triagem (peso e pressão).
        cls.paciente_b = env["res.partner"].create({
            "name": "Paciente Unidade B (AC7)", "is_paciente": True,
            "company_id": cls.unidade_b.id})
        profissional = env["hr.employee"].create({
            "name": "Enfermeira B (AC7)", "company_id": cls.unidade_b.id,
            "is_profissional_saude": True})
        tipo = env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            env["gz.clinica.tipo.consulta"].create({"name": "Tipo AC7"})
        cls.consulta_b = env["gz.clinica.consulta"].create({
            "paciente_id": cls.paciente_b.id, "profissional_id": profissional.id,
            "tipo_consulta_id": tipo.id, "data_hora": "2031-03-10 13:00:00"})
        env["gz.clinica.triagem"].create({
            "paciente_id": cls.paciente_b.id, "consulta_id": cls.consulta_b.id,
            "peso": 81.5, "pressao_sistolica": 140, "pressao_diastolica": 90})

    # ── auxiliares ─────────────────────────────────────────────────────────────────
    def _rpc(self, usuario, modelo, metodo, args, kwargs=None, botao=False):
        self.env.flush_all()
        self.env.invalidate_all()       # a requisição usa o cache da transação do teste
        self.authenticate(usuario.login, usuario.login)
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        resposta = self.opener.post("%s%s/%s.%s" % (self.base_url(), rota, modelo, metodo), json={
            "id": 0, "jsonrpc": "2.0", "method": "call",
            "params": {"model": modelo, "method": metodo, "args": args,
                       "kwargs": kwargs or {}}})
        resposta.raise_for_status()
        dados = resposta.json()
        return dados.get("result"), (dados.get("error") or {}).get("data")

    def _de_fora(self):
        return (self.portal, self.interno, self.secretaria, self.recepcao_a)

    # ── R1: sinais vitais ─────────────────────────────────────────────────────────
    def test_sinais_vitais_nao_saem_por_rpc(self):
        """R1: portal, interno sem papel, secretária e recepção da unidade A não leem por RPC os
        sinais vitais do paciente da unidade B."""
        falhas = []
        for usuario in self._de_fora():
            resultado, erro = self._rpc(usuario, "res.partner", "gz_serie_sinais_vitais", [],
                                        {"paciente_id": self.paciente_b.id})
            if resultado or not erro or PRIVADO not in (erro.get("message") or ""):
                falhas.append("%s recebeu %r" % (usuario.login,
                                                 resultado if resultado else erro))
        self.assertFalse(falhas, "sinais vitais saindo por RPC:\n  " + "\n  ".join(falhas))

    def test_sinais_vitais_continuam_para_o_python(self):
        """Guarda: quem chama em Python (tela, API) continua recebendo a série."""
        serie = self.env["res.partner"].gz_serie_sinais_vitais(paciente_id=self.paciente_b.id)
        self.assertEqual(serie[0]["peso"], 81.5)
        self.assertEqual(serie[0]["pressao"], "140/90")

    # ── privados ──────────────────────────────────────────────────────────────────
    def test_ajudantes_sao_privados(self):
        publicos = []
        for modelo, metodo in PRIVADOS:
            try:
                get_public_method(self.env[modelo], metodo)
            except AccessError:
                continue
            publicos.append("%s.%s" % (modelo, metodo))
        self.assertEqual(publicos, [], "métodos internos do gz_clinica ainda chamáveis por RPC")

    def test_ajudantes_sao_privados_por_rpc(self):
        """Pelo `/web/dataset/call_kw` de verdade, como portal, interno e secretária: a recusa vem
        antes de qualquer efeito (nem o código do aplicativo sai para o CPF de outra pessoa)."""
        acessos = self.env["gz.clinica.paciente.acesso"].sudo()
        antes = acessos.search_count([])
        falhas = []
        for usuario in (self.portal, self.interno, self.secretaria):
            for modelo, metodo in PRIVADOS:
                resultado, erro = self._rpc(usuario, modelo, metodo, [])
                mensagem = (erro or {}).get("message") or ""
                if not erro or erro.get("name") != ACESSO or PRIVADO not in mensagem:
                    falhas.append("%s → %s.%s: %r" % (usuario.login, modelo, metodo,
                                                      mensagem[:160] or resultado))
        self.assertFalse(falhas, "%d chamadas aceitas por RPC:\n  %s"
                         % (len(falhas), "\n  ".join(falhas[:40])))
        self.assertEqual(acessos.search_count([]), antes, "nenhum código de acesso nasceu")

    # ── varredura ─────────────────────────────────────────────────────────────────
    def test_varredura_publicos_com_sudo(self):
        """Todo método público do gz_clinica que chega a `sudo` está em EXCECOES (com o motivo)."""
        achados = publicos_com_sudo(get_module_path("gz_clinica"))
        sem_motivo = sorted("%s.%s (%s)" % (m, n, arq) for (m, n), arq in achados.items()
                            if (m, n) not in EXCECOES)
        self.assertFalse(sem_motivo,
                         "método público chega a sudo sem conferência registrada — torne-o "
                         "@api.private ou confira antes do sudo e justifique em EXCECOES:\n  "
                         + "\n  ".join(sem_motivo))
        sobrando = sorted("%s.%s" % chave for chave in EXCECOES if chave not in achados)
        self.assertFalse(sobrando, "EXCECOES desatualizada (já não chegam a sudo ou são "
                                   "privados): %s" % sobrando)

    def test_botoes_continuam_publicos(self):
        """Guarda: os botões das telas e o calendário (JS) continuam chamáveis."""
        for modelo, metodo in list(EXCECOES) + [("gz.clinica.consulta", "get_unusual_days")]:
            self.assertTrue(get_public_method(self.env[modelo], metodo), "%s.%s" % (modelo, metodo))

    # ── botões: conferência antes do sudo ─────────────────────────────────────────
    def test_botao_da_consulta_confere_papel_e_unidade(self):
        """Guarda: o check-in por RPC recusa o interno sem papel e a recepção de outra unidade."""
        for usuario in (self.interno, self.secretaria, self.recepcao_a):
            resultado, erro = self._rpc(usuario, "gz.clinica.consulta", "action_fazer_checkin",
                                        [self.consulta_b.ids], botao=True)
            self.assertTrue(erro, "%s fez check-in na unidade B: %r" % (usuario.login, resultado))
        self.consulta_b.invalidate_recordset()
        self.assertEqual(self.consulta_b.estado, "agendada")

    def test_sorteio_so_abre_quem_escreve(self):
        """Guarda: o portal e a recepção LEEM sorteio; abrir (gerar os números em sudo) exige
        escrita. Antes a escrita sem sudo do fim já desfazia tudo; agora a recusa vem antes."""
        sorteio = self.env["gz.clinica.sorteio"].create({
            "name": "Sorteio AC7", "premio": "Prêmio AC7", "data_sorteio": "2031-04-01 15:00:00"})
        numeros = self.env["gz.clinica.sorteio.numero"].sudo()
        for usuario in (self.portal, self.recepcao_a):
            resultado, erro = self._rpc(usuario, "gz.clinica.sorteio", "action_abrir",
                                        [sorteio.ids], botao=True)
            self.assertTrue(erro, "%s abriu o sorteio: %r" % (usuario.login, resultado))
            self.assertEqual(erro["name"], ACESSO, erro.get("message"))
        self.assertFalse(numeros.search_count([("sorteio_id", "=", sorteio.id)]))
        sorteio.invalidate_recordset()
        self.assertEqual(sorteio.estado, "rascunho")

    def test_calendario_continua_para_a_equipe(self):
        """Guarda: o sombreado dos dias fechados (JS do calendário) continua para a recepção."""
        resultado, erro = self._rpc(self.recepcao_a, "gz.clinica.consulta", "get_unusual_days",
                                    ["2031-03-01 03:00:00", "2031-03-08 02:59:59"])
        self.assertFalse(erro, erro and erro.get("message"))
        self.assertIn("2031-03-01", resultado)
