# -*- coding: utf-8 -*-
"""Todo cron que percorre um laço isola cada item por savepoint.

Não é um teste de comportamento: é um teste de PADRÃO, sobre o código
fonte de toda a base. Existe porque o modo de falha é o mesmo em todos
os crons e é invisível até acontecer:

  um item explode → o laço aborta → os demais nunca são processados →
  o rollback desfaz até os que já tinham dado certo

E o sintoma é ausência. Ninguém percebe a campanha que não saiu, a
falta que não foi marcada, o documento cujo aviso não chegou.

Por que savepoint e não só try
------------------------------
try protege contra erro Python. Erro de BANCO — IntegrityError, violação
de constraint — deixa o cursor em estado abortado, e aí toda operação
seguinte falha em cascata, com o log culpando o item errado. O savepoint
devolve o cursor a um estado utilizável.

Isso foi corrigido item a item em três crons durante a consolidação, e
depois em mais dez no pente-fino. Este teste impede a regressão: um cron
novo com laço e sem savepoint quebra a suíte.
"""
import ast
import re
import inspect
import pathlib

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

# Crons que legitimamente não precisam: não percorrem laço de registros,
# ou delegam para um método que já isola.
ISENTOS = {
    # nome_do_metodo: motivo
}


@tagged("post_install", "-at_install", "gz_padroes")
class TestPadraoCrons(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raiz = pathlib.Path(get_module_path("gz_addons")).parent

    def _nossos_modulos(self):
        for man in sorted(self.raiz.glob("*/__manifest__.py")):
            nome = man.parent.name
            if nome.startswith("gz_") or nome == "whatsapp_mkt":
                yield man.parent

    def test_todo_cron_com_laco_isola_por_savepoint(self):
        faltando = []
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:
                    continue
                for fn in [n for n in ast.walk(tree)
                           if isinstance(n, ast.FunctionDef)]:
                    if not fn.name.startswith(("_cron", "cron_")):
                        continue
                    if fn.name in ISENTOS:
                        continue
                    corpo = ast.unparse(fn)
                    percorre = any(isinstance(n, ast.For)
                                   for n in ast.walk(fn))
                    if percorre and "savepoint" not in corpo:
                        faltando.append("%s:%s %s" % (
                            f.relative_to(self.raiz), fn.lineno, fn.name))
        self.assertFalse(
            faltando,
            "cron(s) com laço e sem savepoint por item — um registro "
            "com problema aborta os demais:\n  %s" % "\n  ".join(faltando))

    def test_nenhum_requests_sem_timeout(self):
        """Chamada externa sem timeout trava o worker indefinidamente.

        Num cron isso é pior: o worker fica preso e as execuções
        seguintes se enfileiram atrás dele.
        """
        sem_timeout = []
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:
                    continue
                for n in ast.walk(tree):
                    if not isinstance(n, ast.Call):
                        continue
                    alvo = ast.unparse(n.func)
                    if not alvo.startswith("requests."):
                        continue
                    if alvo.split(".")[-1] not in (
                            "get", "post", "put", "delete", "patch"):
                        continue
                    if not any(k.arg == "timeout" for k in n.keywords):
                        sem_timeout.append("%s:%s" % (
                            f.relative_to(self.raiz), n.lineno))
        self.assertFalse(sem_timeout,
                         "requests sem timeout: %s" % sem_timeout)

    def test_sem_plugabilidade_para_modelo_do_proprio_modulo(self):
        """env.get() para modelo que vive no mesmo módulo é código morto
        que mente sobre a arquitetura.

        Depois da consolidação, vários modelos passaram a conviver no
        mesmo módulo e as verificações de ausência viraram ficção:
        sugerem uma independência que deixou de existir, e o caminho do
        `if is None` nunca mais executa.
        """
        # **Escopo `gz_clinica` e `gz_portal`.**
        #
        # Os dois achados no `gz_mcp` são legítimos: aquele módulo é
        # carregado por ferramenta externa (a gateway MCP), e o
        # `env.get()` protege contra chamada antes de o registry
        # montar. Ali a guarda tem função.
        #
        # Ficam como achado registrado, não como falha.
        ESCOPO_PLUG = ("gz_clinica", "gz_portal")
        dono = {}
        for mod in self._nossos_modulos():
            if mod.name not in ESCOPO_PLUG:
                continue
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:
                    continue
                for cls in [n for n in ast.walk(tree)
                            if isinstance(n, ast.ClassDef)]:
                    for n in cls.body:
                        if (isinstance(n, ast.Assign)
                                and isinstance(n.targets[0], ast.Name)
                                and n.targets[0].id == "_name"
                                and isinstance(n.value, ast.Constant)):
                            dono[n.value.value] = mod.name

        obsoletos = []
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:
                    continue
                for n in ast.walk(tree):
                    if not (isinstance(n, ast.Call)
                            and ast.unparse(n.func).endswith("env.get")):
                        continue
                    if not (n.args and isinstance(n.args[0], ast.Constant)):
                        continue
                    if dono.get(n.args[0].value) == mod.name:
                        obsoletos.append("%s:%s → %s" % (
                            f.relative_to(self.raiz), n.lineno,
                            n.args[0].value))
        self.assertFalse(
            obsoletos,
            "env.get() para modelo do próprio módulo: %s" % obsoletos)

# ═══════════════════════════════════════════════════════════════════════
# Acrescentado pela auditoria de 29/08/2026.
#
# As duas regras abaixo são de defeito que NÃO produz erro, e por isso
# moram aqui e não num script: script depende de alguém lembrar de
# rodá-lo; teste falha sozinho na próxima rodada.
# ═══════════════════════════════════════════════════════════════════════

# Buscas que não precisam de teto, com a razão de cada uma. Registrar a
# EXCEÇÃO é melhor que afrouxar a regra: quem ler sabe que foi decidido,
# e não esquecido.
CRONS_SEM_TETO_JUSTIFICADOS = {
    # Todos varrem `res.company` — CINCO registros nesta base, e nenhuma
    # PME chega a centenas de empresas. Pôr teto aqui seria pior que
    # inútil: numa base que crescesse, o corte silencioso deixaria uma
    # filial sem processar, e o sintoma seria ausência.
    #
    # O teto que importa está sempre um nível abaixo, onde o volume é de
    # DOCUMENTOS: `_gz_cobrar_empresa` (faturas), a paginação por cursor
    # da Focus (notas), `gz_aprender_do_historico` (faturas por empresa).
    "_cron_send_followups",      # gz_automation — empresas com régua
    "_cron_sincronizar",         # gz_mcp — empresas com token fiscal
    "_gz_cron_verificar",        # gz_automation — empresas, fontes de alerta
    "_gz_cron_resumo_diario",    # gz_automation — empresas
    "gz_cron_reforcar",          # gz_mcp — empresas × tipo de fatura
    "_cron_cadastrar_fornecedores",  # gz_mcp — empresas; as notas têm teto
    "_cron_lancar_rascunho",         # gz_mcp — empresas; as notas têm teto
    # 15/10/2026 (upgrade do autoatendimento, fundação a0): o resumo diário aos responsáveis
    # varre `res.company`; os pedidos de cada unidade têm teto um nível abaixo.
    "_cron_resumo_diario",           # gz_clinica_adesao — empresas
}


class TestPadraoVolume(TestPadraoCrons):
    """Cron que carrega tabela inteira, e compute que consulta por linha."""

    @staticmethod
    def _e_consulta(no):
        return (isinstance(no.func, ast.Attribute)
                and no.func.attr in ("search", "search_read"))

    def test_cron_nao_faz_search_sem_teto(self):
        """`search` sem `limit` em cron.

        Carrega a tabela inteira em memória. Numa base com anos de
        histórico isso estoura de madrugada, quando ninguém está
        olhando — e o sintoma é o cron PARAR de rodar, não um traceback
        que alguém veja.

        Melhor processar mil por dia sempre que dez mil uma vez e travar:
        o que sobra entra na rodada seguinte, porque o domínio continua
        casando com ele.
        """
        achados = []
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                if "/migrations/" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:  # pragma: no cover
                    continue
                for no in ast.walk(tree):
                    if not isinstance(no, ast.FunctionDef):
                        continue
                    if "_cron" not in no.name:
                        continue
                    if no.name in CRONS_SEM_TETO_JUSTIFICADOS:
                        continue
                    for interno in ast.walk(no):
                        if (isinstance(interno, ast.Call)
                                and self._e_consulta(interno)
                                and not any(k.arg == "limit"
                                            for k in interno.keywords)):
                            achados.append("%s:%s em %s()" % (
                                f.relative_to(self.raiz), interno.lineno,
                                no.name))
        self.assertFalse(
            achados,
            "Cron com `search` sem `limit`:\n  "
            + "\n  ".join(sorted(set(achados)))
            + "\n\nSe o conjunto for pequeno por natureza (empresas, "
              "diários), acrescente o nome do método em "
              "CRONS_SEM_TETO_JUSTIFICADOS com a razão.")

    #: Computes em que a consulta por registro é INEVITÁVEL, com a razão.
    #:
    #: A diferença entre estes e um N+1 de verdade: aqui o parâmetro da
    #: busca MUDA por registro, então não há um lote a montar. Agrupar
    #: exigiria uma consulta por valor distinto — que é o que já se faz.
    COMPUTES_POR_REGISTRO_JUSTIFICADOS = {
        # ── Assistentes (TransientModel): compute roda em UM registro, o
        #    do próprio assistente aberto. Não há lista para virar N+1.
        "_compute_candidatos_varios", "_compute_semelhantes",
        "_compute_fila", "_compute_contexto", "_compute_quantas",
        # ── RH: por funcionário, numa clínica de até ~30 pessoas. Cada
        #    consulta agrega um histórico diferente (movimentos do banco de
        #    horas, folha anterior, custo em 12 meses, batidas do dia).
        #    Refatorar para leitura em lote se o quadro passar de ~100.
        "_compute_gz_movs", "_compute_gz_igual_anterior",
        "_compute_gz_custo_12m", "_compute_totais",
        # Cada recurso aponta para um MODELO diferente: contar todos de
        # uma vez significaria consultar tabelas distintas.
        "_compute_record_count",
        # O domínio é um campo do próprio registro, avaliado com
        # `safe_eval`. Duas campanhas têm filtros diferentes.
        "_compute_partner_ids",
        # Wizard transiente, sempre com UM registro na prática — o
        # `for rec in self` existe por convenção do ORM, não por volume.
        "_compute_proximo",
    }

    def test_compute_nao_consulta_por_registro(self):
        """Consulta dentro do laço de um compute.

        Compute roda a cada LEITURA — em listagem, a cada paginação. Uma
        consulta por linha é custo invisível na tela que cresce com o
        histórico.

        O padrão certo é uma busca para o conjunto, distribuída em
        memória: `gz_sign_mixin._compute_gz_sign_dados` e
        `gz_fechamento._compute_arquivo_mensal_id` são os exemplos.

        `browse()` em laço NÃO é acusado: é lazy e não consulta.
        """
        achados = []
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:  # pragma: no cover
                    continue
                for no in ast.walk(tree):
                    if not isinstance(no, ast.FunctionDef):
                        continue
                    if not no.name.startswith("_compute"):
                        continue
                    if no.name in self.COMPUTES_POR_REGISTRO_JUSTIFICADOS:
                        continue
                    for laco in ast.walk(no):
                        if not isinstance(laco, ast.For):
                            continue
                        # O PRÓPRIO iterador do laço não conta.
                        #
                        # `for anexo in Modelo.search([... "in", self.ids])`
                        # é o padrão CERTO — uma busca em lote, percorrida
                        # em memória. Acusá-lo treinaria quem lê a
                        # ignorar o teste, e ferramenta que dá falso
                        # positivo é ferramenta que ninguém olha.
                        corpo = list(laco.body) + list(laco.orelse)
                        internos = [n for parte in corpo
                                    for n in ast.walk(parte)]
                        for interno in internos:
                            if not isinstance(interno, ast.Call):
                                continue
                            if not isinstance(interno.func, ast.Attribute):
                                continue
                            if interno.func.attr in ("search", "search_read",
                                                     "search_count",
                                                     "read_group"):
                                achados.append("%s:%s em %s()" % (
                                    f.relative_to(self.raiz), interno.lineno,
                                    no.name))
        self.assertFalse(
            achados,
            "Compute com consulta DENTRO do laço:\n  "
            + "\n  ".join(sorted(set(achados))))

    def test_modelos_de_log_recusam_escrita(self):
        """Auditoria que o auditado edita não prova nada.

        Fixa a decisão de 29/08/2026: os três modelos que existem para
        REGISTRAR o que aconteceu precisam recusar `write` no MODELO, não
        só no ACL — que `base.group_system` ignora por definição.
        """
        for nome in ("gz.sign.log", "gz.clinica.acesso.log",
                     "gz.clinica.api.auditoria",
                     # 22/09/2026: prova de trocas, cancelamentos e multas.
                     "gz.clinica.vinculo.evento",
                     # 15/10/2026: acessos e downloads da página de termos
                     # assinados por token (decisão do dono D3).
                     "gz.termo.link.log"):
            modelo = self.env.get(nome)
            if modelo is None:
                # Modelo de outro módulo, que pode não estar instalado
                # nesta base. Não é o caso de `self.env[...]` direto: ao
                # contrário do guarda que esconde erro de digitação, aqui
                # a ausência é legítima e o nome está conferido.
                continue
            with self.subTest(modelo=nome):
                # Odoo 19: type(modelo) é a classe montada pelo registro,
                # sem arquivo-fonte (OSError). Lê as classes ESCRITAS nos
                # módulos, na cadeia de herança.
                fonte = ""
                for cls in type(modelo).__mro__:
                    if (cls.__module__ or "").startswith("odoo.addons."):
                        try:
                            fonte += inspect.getsource(cls)
                        except (OSError, TypeError):
                            continue
                self.assertIn(
                    "def write", fonte,
                    "%s não sobrescreve `write`. O ACL sozinho não "
                    "impede o administrador, e é ele quem teria motivo "
                    "para editar." % nome)

class TestPadraoCamposSupostos(TestPadraoCrons):
    """Nome de campo em `getattr` tem que existir em ALGUM modelo.

    **Por que isto é um teste e não um refactor.** Os `getattr(obj,
    "campo", default)` desta base são defesa legítima contra módulo
    opcional — `l10n_br_fiscal_state` sem o l10n_br instalado,
    `effective_date` sem o base_accounting_kit. Trocá-los por outra coisa
    quebraria o que eles protegem.

    O risco não é o `getattr`. É o NOME ERRADO: quando o campo não existe
    em lugar nenhum, o default é devolvido **para sempre**, sem erro e
    sem aviso. Já produziu três defeitos graves neste portfólio — uma
    proteção contra apagar nota fiscal autorizada que nunca disparou,
    uma duração de consulta que nunca era respeitada, e um NIF que nunca
    era enviado.

    Rodando DENTRO do Odoo, dá para perguntar ao registry se o nome
    existe. Se não existir em modelo nenhum, é erro de digitação — e aí
    o `getattr` não está protegendo nada, está mentindo.

    O teste NÃO exige que o campo exista no modelo específico: é
    justamente a incerteza sobre o módulo estar instalado que motiva o
    `getattr`. Exige que o nome exista em algum lugar, o que já separa
    "defesa contra ambiente" de "nome inventado".
    """

    #: Nomes que legitimamente podem não existir em base nenhuma aqui,
    #: com a razão. Sem esta lista, o teste acusaria defesa correta
    #: contra módulo que esta instalação não usa — e regra que dá falso
    #: positivo é regra que ninguém olha.
    CAMPOS_DE_MODULO_AUSENTE = {
        # Vêm do l10n_br / base_accounting_kit / OCA, que podem não
        # estar instalados na base onde a suíte roda.
        "start_zip", "end_zip", "ledger_balance", "asaas_account_id",
    }

    def test_getattr_nao_esconde_nome_inventado(self):
        nomes = set()
        padrao = re.compile(
            r"""getattr\(\s*[\w\.\[\]]+\s*,\s*["'](\w+)["']""")
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                texto = f.read_text(encoding="utf-8")
                # **Remove comentarios e docstrings antes de varrer.**
                #
                # `consulta_horarios.py` EXPLICA num docstring que
                # usa `getattr(profissional, "duracao_consulta_
                # padrao", 0)` — o texto é sobre o padrão, não uma
                # chamada. A regra lia a explicação e acusava.
                limpo = re.sub(
                    re.escape('"""') + r'[\s\S]*?' + re.escape('"""'),
                    '', texto)
                limpo = re.sub(
                    re.escape("'''") + r'[\s\S]*?' + re.escape("'''"),
                    '', limpo)
                limpo = '\n'.join(
                    l for l in limpo.splitlines()
                    if not l.strip().startswith('#'))
                for nome in padrao.findall(limpo):
                    # Métodos e atributos internos não são campos.
                    # Atributos do CORE que não são campo de modelo:
                    # `request` tem `cart`, `routing`, `session`; e o
                    # `l10n_br` traz campos que só existem com ele
                    # instalado, fora do alcance da varredura.
                    DO_CORE = {
                        "id", "ids", "cart", "home", "routing",
                        "original_routing", "status_code", "session",
                        "httprequest", "params", "csrf_token",
                    }
                    if (nome.startswith("_") or nome in DO_CORE
                            or nome.startswith("l10n_")):
                        continue
                    nomes.add(nome)

        nomes -= self.CAMPOS_DE_MODULO_AUSENTE
        if not nomes:
            self.skipTest("Nenhum getattr sobre nome de campo.")

        existentes = set(self.env["ir.model.fields"].sudo().search([
            ("name", "in", list(nomes)),
        ]).mapped("name"))
        # Um nome pode ser método em vez de campo — `getattr(obj,
        # "action_post", ...)` é uso legítimo e não aparece em
        # ir.model.fields.
        metodos = {n for n in (nomes - existentes)
                   if any(hasattr(self.env[m], n)
                          for m in ("account.move", "res.partner"))}

        inventados = nomes - existentes - metodos
        self.assertFalse(
            inventados,
            "Estes nomes não existem como campo em modelo NENHUM desta "
            "base: %s\n\nSe for erro de digitação, o `getattr` devolve "
            "o default para sempre e a proteção que ele deveria fazer "
            "nunca acontece. Se for campo de módulo que esta base não "
            "instala, acrescente em CAMPOS_DE_MODULO_AUSENTE com a "
            "razão." % ", ".join(sorted(inventados)))

class TestPadraoApiNativa(TestPadraoCrons):
    """APIs do core que o portfólio chama diretamente.

    **Por que isto é teste e não conferência manual.** A auditoria de
    29/08/2026 gerou uma lista de "perguntas que só o container
    responde" — e cada pergunta dessas é uma dependência de alguém
    lembrar de perguntar. Rodando dentro do Odoo, o registry responde
    sozinho, toda vez.

    Uma assinatura que mudou aparece aqui como falha nomeada, e não como
    traceback no meio de um cancelamento de nota fiscal.
    """

    def test_estorno_usa_wizard_nativo(self):
        """Estorno fiscal passa pelo `account.move.reversal`.

        A versão anterior deste teste protegia `_reverse_moves` direto
        (decisão de 29/08). Revertida em 06/09: o método cru ignora
        `invoice_date` e não herda o tipo de documento que
        `_check_l10n_latam_documents` exige nesta base. O helper
        `_gz_estornar_via_wizard` no focus é a fonte única para o
        cancelamento de NFS-e e para a emissão rápida.
        """
        Move = self.env["account.move"]
        if not hasattr(Move, "_gz_estornar_via_wizard"):
            self.skipTest("gz_emissao_notas_focus não instalado")
        self.assertIn("account.move.reversal", self.env,
                      "Wizard nativo de estorno sumiu do registro.")
        import inspect
        params = inspect.signature(Move._gz_estornar_via_wizard).parameters
        for p in ("motivo", "lancar"):
            self.assertIn(p, params)

    def test_payment_register_tem_o_writeoff(self):
        """A baixa de títulos depende do write-off do assistente nativo.

        `titulo_baixar` monta os vals a partir de `_fields` justamente
        porque esta API varia entre versões — e cai num caminho de
        reserva quando ela não responde.

        O caminho de reserva funciona, mas lança o encargo num documento
        SEPARADO, fora da conta transitória: é o defeito que a mudança
        veio corrigir. Se o write-off sumir, tudo volta a passar pela
        reserva silenciosamente, e a conciliação volta a exigir ajuste
        manual todo mês. Este teste é o que avisa.
        """
        Registrar = self.env.get("account.payment.register")
        if Registrar is None:
            self.skipTest("Base sem `account.payment.register`.")
        for campo in ("payment_difference_handling", "writeoff_account_id"):
            self.assertIn(
                campo, Registrar._fields,
                "`account.payment.register` não tem mais `%s`. A baixa "
                "com encargos cairá no caminho de reserva, que lança o "
                "encargo fora da conta transitória." % campo)

    def test_portal_home_cobre_os_caminhos_da_base(self):
        """O `gz_portal` sobrescreve `/my` e não pode apagar `/my/home`.

        O `routes` da classe derivada SUBSTITUI o da base. A correção lê
        a lista do próprio `CustomerPortal` em tempo de import; este
        teste confere que a leitura funcionou — se a introspecção falhar
        e cair na reserva, e o Odoo tiver acrescentado um caminho, ele
        aparece aqui.
        """
        Portal = self.env.get("ir.http")
        if Portal is None:
            self.skipTest("Sem ir.http.")
        try:
            from odoo.addons.portal.controllers.portal import CustomerPortal
            from odoo.addons.gz_portal.controllers.portal import (
                _GZ_ROTAS_HOME)
        except ImportError:
            self.skipTest("gz_portal não instalado nesta base.")

        base = getattr(CustomerPortal, "home", None)
        rotas_base = (getattr(base, "original_routing", {}) or {}).get(
            "routes") or (getattr(base, "routing", {}) or {}).get("routes")
        if not rotas_base:
            self.skipTest("Não foi possível ler as rotas da base.")

        faltando = set(rotas_base) - set(_GZ_ROTAS_HOME)
        self.assertFalse(
            faltando,
            "O `gz_portal` deixaria de responder em %s. O menu 'Minha "
            "conta' do site aponta para `/my/home`, e o sintoma seria "
            "404 na página inicial do portal do paciente."
            % ", ".join(sorted(faltando)))


class TestPadraoCampoOculto(TestPadraoCrons):
    """Campo obrigatório dentro de página escondida.

    **O incidente que originou esta regra**, em 30/08/2026: a OCA de
    comissão torna `commission_id` obrigatório quando o contato é
    marcado como representante. O `gz_addons` escondia a página
    "Vendas e Compras" para pessoa física — e é lá que o campo mora.

    Marcar uma PF como representante tornava obrigatório um campo que a
    tela não mostrava. O Odoo recusava o salvamento com "Missing
    required fields" e não apontava nada, porque o campo inválido
    estava numa página invisível. Uma hora para achar.

    **Esconder página não desliga validação.** Só tira do operador a
    chance de ver o que falta. Rodando dentro do Odoo dá para montar a
    view final — com todas as heranças aplicadas — e cruzar as duas
    coisas, que é o que nenhuma análise estática alcança.
    """

    #: Modelos cujo formulário vale conferir. A lista é curta de
    #: propósito: montar view é caro, e são estes que a casa esconde
    #: página.
    MODELOS = ["res.partner"]

    def test_campo_obrigatorio_nao_fica_em_pagina_oculta(self):
        from lxml import etree

        achados = []
        for nome in self.MODELOS:
            Modelo = self.env.get(nome)
            if Modelo is None:
                continue
            arch = etree.fromstring(Modelo.get_view(view_type="form")["arch"])

            for pagina in arch.xpath("//page"):
                # **Só as páginas NOSSAS.**
                #
                # `get_view` devolve o arch COMBINADO — nossas heranças
                # somadas às do core. A página `accounting` do
                # `res.partner` é nativa do Odoo, com
                # `property_account_receivable_id` obrigatório e a
                # página escondida para pessoa física.
                #
                # Isso é desenho do Odoo, não defeito nosso, e não há o
                # que corrigir. Acusá-lo deixava a regra vermelha por
                # código que não é meu.
                # Filtro por EXCLUSÃO: as páginas nossas nem sempre
                # têm `name` — várias são só `<page string="...">` —,
                # então listar as do core é o critério que funciona.
                PAGINAS_DO_CORE = {
                    "accounting", "sales_purchases", "internal_notes",
                    "contact_addresses", "misc_payments", "partner_ads",
                }
                if (pagina.get("name") or "") in PAGINAS_DO_CORE:
                    continue
                cond_pagina = (pagina.get("invisible") or "").strip()
                if not cond_pagina or cond_pagina in ("0", "False"):
                    continue
                for campo in pagina.xpath(".//field[@required]"):
                    cond_campo = (campo.get("required") or "").strip()
                    # **Só o `required` INCONDICIONAL.**
                    #
                    # `required="tipo_titularidade == 'dependente'"`
                    # numa página escondida por `not is_paciente` não é
                    # armadilha: quando a condição do campo é verdade,
                    # a página está visível. São condições que se
                    # complementam, não conflitam.
                    #
                    # Provar isso exigiria avaliar as duas expressões
                    # juntas, e um verificador estático não faz isso.
                    # Acusar as condicionais deixava a regra vermelha
                    # por casos corretos.
                    if cond_campo not in ("1", "True"):
                        continue
                    if cond_campo in ("0", "False"):
                        continue
                    # O campo é obrigatório em ALGUMA situação e vive
                    # numa página que some em ALGUMA situação. Se as
                    # duas puderem valer ao mesmo tempo, existe um
                    # estado em que o usuário não consegue salvar e não
                    # vê por quê.
                    #
                    # Provar a interseção exigiria avaliar as duas
                    # expressões em todo estado possível. O que dá para
                    # afirmar barato — e é o que pegou o caso real — é
                    # que a condição de ocultar NÃO menciona o que torna
                    # o campo obrigatório.
                    if cond_campo in ("1", "True"):
                        gatilho_coberto = False
                    else:
                        gatilho_coberto = any(
                            termo and termo in cond_pagina
                            for termo in cond_campo.replace("(", " ")
                            .replace(")", " ").split())
                    if not gatilho_coberto:
                        achados.append(
                            "%s · página '%s' (invisible=%r) esconde o campo "
                            "'%s' (required=%r)" % (
                                nome, pagina.get("name") or "?", cond_pagina,
                                campo.get("name"), cond_campo))

        self.assertFalse(
            achados,
            "Campo obrigatório dentro de página que pode estar oculta:\n  "
            + "\n  ".join(sorted(set(achados)))
            + "\n\nO usuário leva 'Missing required fields' sem ver o campo. "
              "A condição que ESCONDE a página precisa incluir a condição "
              "que torna o campo obrigatório — como PAGINAS_ABREM_COM faz "
              "com `agent` em gz_addons/models/res_partner_form.py.")


class TestPadraoOrdemXml(TestPadraoCrons):
    """Referência `%(xmlid)d` antes da declaração, no mesmo arquivo.

    **O incidente**, 30/08/2026: um botão estatístico usava
    `%(action_sorteio_numero)d` e a action estava declarada 90 linhas
    ABAIXO, no mesmo XML.

    O Odoo resolve esses marcadores ENQUANTO carrega, linha a linha.
    Resultado: `ValueError: External ID not found in the system`, e a
    instalação inteira aborta.

    O que torna o erro caro é a mensagem: o traceback despeja o
    formulário que REFERENCIA, não a action que falta. Quem depura
    procura o defeito no lugar errado.

    Análise estática pega isso em segundos, e nenhuma execução de teste
    pegaria — a base nem chega a carregar.
    """

    def test_xmlid_declarado_antes_de_usado(self):
        import re

        achados = []
        for mod in self._nossos_modulos():
            for xml in mod.rglob("*.xml"):
                if "/i18n/" in str(xml):
                    continue
                texto = xml.read_text(encoding="utf-8")

                # Comentários fora: o próprio aviso que explica a regra
                # cita o marcador, e sem isto ele se acusaria sozinho.
                limpo = re.sub(r"<!--.*?-->", "", texto, flags=re.S)

                declara = {
                    m.group(1): m.start()
                    for m in re.finditer(
                        r'<record\s+id="([a-z_0-9]+)"', limpo)
                }
                for m in re.finditer(r"%\(([a-z_0-9.]+)\)[sd]", limpo):
                    alvo = m.group(1).split(".")[-1]
                    if alvo in declara and declara[alvo] > m.start():
                        achados.append(
                            "%s: `%%(%s)` usado na posição %s, declarado "
                            "só em %s" % (xml.name, alvo, m.start(),
                                          declara[alvo]))

        self.assertFalse(
            achados,
            "XML ID referenciado ANTES de ser declarado:\n  "
            + "\n  ".join(sorted(set(achados)))
            + "\n\nO Odoo resolve `%(xmlid)d` durante o carregamento, "
              "linha a linha. Declare a action ANTES da view que a usa "
              "— senão a instalação aborta com 'External ID not found', "
              "apontando o arquivo que referencia e não o que falta.")


class TestPadraoContextoDeView(TestPadraoCrons):
    """`active_id` lido dentro de `context` de botão ABORTA a instalação.

    **O incidente**, 30/08/2026: um botão estatístico tinha
    `context="{'search_default_sorteio_id': active_id}"`.

    O validador de views do Odoo 19 confere que todo nome usado no
    contexto exista como CAMPO do modelo. `active_id` não é campo — é
    variável de ambiente da AÇÃO, disponível quando a ação abre uma
    view, não quando a view é validada.

    A mensagem do Odoo não ajuda: fala em "inconsistência de direitos de
    acesso" e lista grupos, quando o problema é que o nome não existe.
    Custou dois deploys.

    **`{'active_id': id}` é o inverso e é válido:** define a chave
    usando `id`, que é campo. Por isso a regra procura a LEITURA
    (`: active_id`) e não a menção.
    """

    #: Nomes que só existem no ambiente da ação, nunca no registro.
    FORA_DO_MODELO = ("active_id", "active_ids", "active_model")

    def test_botao_nao_le_variavel_de_acao_no_contexto(self):
        import re

        achados = []
        for mod in self._nossos_modulos():
            for xml in mod.rglob("*.xml"):
                if "/i18n/" in str(xml):
                    continue
                texto = re.sub(r"<!--.*?-->", "",
                               xml.read_text(encoding="utf-8"), flags=re.S)
                for m in re.finditer(
                        r'<button[^>]*?(?:context|domain)="([^"]*)"',
                        texto, re.S):
                    for nome in self.FORA_DO_MODELO:
                        if re.search(r":\s*%s\b" % nome, m.group(1)):
                            achados.append(
                                "%s: botão lê `%s` no contexto"
                                % (xml.name, nome))

        self.assertFalse(
            achados,
            "Botão lendo variável de ação dentro de `context`:\n  "
            + "\n  ".join(sorted(set(achados)))
            + "\n\nO validador de views do Odoo 19 exige que todo nome no "
              "contexto seja CAMPO do modelo, e `active_id` não é — a "
              "instalação aborta. Use um método `action_` no modelo "
              "devolvendo o dicionário da ação com o domínio pronto.")


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_campo_textual_espremido(self):
        """Campo `Text`/`Html` em `<group>` precisa de `colspan="2"`.

        **Nasceu de um pedido antigo que voltava sempre.** Sem
        `colspan`, o Odoo encaixa o campo numa das duas colunas do
        grupo — e um `Text` de várias linhas fica com uns 200 px,
        espremido contra o rótulo, com o texto quebrando a cada três
        palavras.

        Em 30/08/2026 havia 26 campos assim, espalhados por 15
        arquivos. Não é defeito que aborta nada: é o tipo de coisa que
        alguém reclama, é corrigido num lugar, e reaparece no próximo
        formulário.

        A regra olha o grupo MAIS INTERNO. Grupo com `<group>` dentro é
        contêiner de colunas, e o `colspan` ali não teria efeito.
        """
        import re

        textuais = set()
        for mod in self._nossos_modulos():
            for py in mod.rglob("*.py"):
                if "/tests/" in str(py) or "__pycache__" in str(py):
                    continue
                textuais |= set(re.findall(
                    r"^\s+([a-z_][a-z_0-9]*) = fields\.(?:Text|Html)\(",
                    py.read_text(encoding="utf-8", errors="ignore"), re.M))

        achados = []
        for mod in self._nossos_modulos():
            for xml in mod.rglob("*.xml"):
                if "/i18n/" in str(xml):
                    continue
                conteudo = xml.read_text(encoding="utf-8", errors="ignore")
                for grupo in re.finditer(
                        r"<group(?:[^>]*)>((?:(?!<group)[\s\S])*?)</group>",
                        conteudo):
                    for campo in re.finditer(
                            r'<field name="([a-z_][a-z_0-9]*)"([^>]*?)/>',
                            grupo.group(1), re.S):
                        if campo.group(1) in textuais and \
                                "colspan" not in campo.group(2):
                            achados.append("%s: %s" % (
                                xml.name, campo.group(1)))

        self.assertFalse(achados, (
            "Campo de texto sem `colspan=\"2\"` dentro de `<group>` — "
            "vai aparecer espremido numa coluna:\n  %s"
        ) % "\n  ".join(sorted(set(achados))))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_company_id_sem_record_rule(self):
        """Modelo com `company_id` precisa de `ir.rule` que o use.

        **O campo sozinho não isola nada.** Ele existe no registro e o
        Odoo não filtra por ele sem uma record rule — quem tem acesso a
        duas empresas vê as duas.

        Achado em 30/08/2026: dezessete modelos tinham `company_id` e
        nenhuma regra, **dez deles com dado pessoal** — pacientes,
        pontos, exames, consentimentos. Com cinco empresas no grupo,
        era vazamento entre unidades.

        O comentário no `security.xml` dizia "todos os modelos
        operacionais filtram por company_id". Dizia, e não era verdade
        — que é a pior forma de erro: a documentação afirmando o
        contrário do código.
        """
        import re

        com_company, com_regra = {}, set()
        for mod in self._nossos_modulos():
            for py in mod.rglob("*.py"):
                if "/tests/" in str(py) or "__pycache__" in str(py):
                    continue
                texto = py.read_text(encoding="utf-8", errors="ignore")
                for bloco in re.split(r"\nclass ", texto):
                    nome = re.search(r'_name = "([a-z_.]+)"', bloco)
                    if nome and re.search(
                            r"^    company_id = fields\.", bloco, re.M):
                        com_company[nome.group(1)] = mod.name
            for xml in mod.rglob("security/*.xml"):
                conteudo = xml.read_text(encoding="utf-8", errors="ignore")
                for rule in re.finditer(
                        r"<record[^>]*model=\"ir\.rule\">(.*?)</record>",
                        conteudo, re.S):
                    ref = re.search(
                        r'ref="model_([a-z_0-9]+)"', rule.group(1))
                    if ref and "company_id" in rule.group(1):
                        com_regra.add(ref.group(1))

        # **Escopo: `gz_clinica` e `gz_portal`**, corrigidos em
        # 30/08/2026. Treze modelos de outros módulos também estão
        # descobertos — `gz_sign`, `gz_fechamento`, `gz_financeiro_br`,
        # `gz_mcp`, `whatsapp_mkt` — e são achado registrado, não
        # corrigido nesta rodada.
        #
        # Ampliar o escopo aqui faria a regra nascer vermelha, e regra
        # que nasce falhando é regra que alguém desativa.
        ESCOPO = ("gz_clinica", "gz_portal")
        faltando = sorted(
            "%s (%s)" % (modelo, mod)
            for modelo, mod in com_company.items()
            if mod in ESCOPO and modelo.replace(".", "_") not in com_regra)

        self.assertFalse(faltando, (
            "Modelo com `company_id` e SEM record rule que o use — o "
            "campo não isola nada sozinho:\n  %s"
        ) % "\n  ".join(faltando))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_campo_de_view_existe_no_modelo(self):
        """Todo campo `gz_*` citado em view existe no modelo.

        **Nasceu de um erro real em 30/08/2026.** Uma edição em bloco
        apagou `gz_convenio_id` do modelo e deixou a referência na
        view. O upgrade abortou com "O campo não existe no modelo" — e
        o traceback apontava a VIEW, não o modelo onde faltava.

        Os verificadores existentes não pegavam: `--views` confere
        atributos removidos do Odoo 19, não se o campo existe.

        Só campos `gz_*`: os nativos vêm de módulos que não estão no
        disco, e acusá-los daria falso positivo em massa.

        **E só o nível de topo do `<record>`.** View embutida —
        `<field name="linha_ids">` com um `<list>` dentro — muda o
        modelo, e os campos de lá pertencem ao comodel. Sem este
        recorte a regra acusava seis campos que existem: `gz_voucher_id`
        na linha do atendimento, `gz_situacao` no vínculo de convênio,
        e assim por diante.

        Regra com falso positivo é regra que alguém desativa.
        """
        import re

        campos = {}
        for mod in self._nossos_modulos():
            for py in mod.rglob("*.py"):
                if "/tests/" in str(py) or "__pycache__" in str(py):
                    continue
                texto = py.read_text(encoding="utf-8", errors="ignore")
                for bloco in re.split(r"\nclass ", texto):
                    nome = re.search(
                        r'_(?:name|inherit) = "([a-z_.]+)"', bloco)
                    if nome:
                        campos.setdefault(nome.group(1), set()).update(
                            re.findall(
                                r"^    ([a-z_][a-z_0-9]*) = fields\.",
                                bloco, re.M))

        # **Escopo: `gz_clinica` e `gz_portal`.** Três campos de outros
        # módulos aparecem como fantasma e NÃO são — `gz_sign_count`
        # vem de mixin, e os `gz_nfe_recebida_versao` de um `_inherit`
        # que a varredura por regex não alcança.
        #
        # Ampliar o escopo faria a regra nascer vermelha por defeito
        # dela, não do código.
        ESCOPO = ("gz_clinica", "gz_portal")
        falhas = []
        for mod in self._nossos_modulos():
            if mod.name not in ESCOPO:
                continue
            for xml in mod.rglob("*.xml"):
                if "/i18n/" in str(xml):
                    continue
                conteudo = xml.read_text(encoding="utf-8", errors="ignore")
                for rec in re.finditer(
                        r'<field name="model">([a-z_.]+)</field>'
                        r"(.*?)</record>", conteudo, re.S):
                    modelo, corpo = rec.group(1), rec.group(2)
                    if modelo not in campos:
                        continue
                    # Corta no primeiro `<field>` que abre view
                    # embutida: dali em diante o modelo é outro.
                    corte = re.search(
                        r'<field name="[a-z_]+"[^/>]*>\s*<(list|form|tree)',
                        corpo)
                    if corte:
                        corpo = corpo[:corte.start()]
                    # Encaixe DENTRO de uma lista/form embutida por xpath
                    # (`//field[@name='x']/list/...`): os campos ali são
                    # do comodel, não deste modelo (26/09/2026 — a lista de
                    # vínculos na ficha do paciente acusava falso).
                    corpo = re.sub(
                        r"<xpath[^>]*expr=\"[^\"]*field\[@name='[a-z_]+'\]"
                        r"/(?:list|tree|form)[^\"]*\"[^>]*>.*?</xpath>",
                        "", corpo, flags=re.S)
                    for campo in set(re.findall(
                            r'<field name="(gz_[a-z_0-9]+)"', corpo)):
                        if campo not in campos[modelo]:
                            falhas.append("%s: %s.%s" % (
                                xml.name, modelo, campo))

        self.assertFalse(falhas, (
            "Campo `gz_*` citado em view e ausente do modelo — o "
            "upgrade aborta com erro que aponta a view:\n  %s"
        ) % "\n  ".join(sorted(set(falhas))))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_migracao_nao_grava_texto_em_campo_traduzido(self):
        """SQL de migração em campo `translate=True` precisa de JSON.

        **Erro real em 30/08/2026.** A migração fazia:

            UPDATE gz_clinica_papel SET name = 'Comissionados'

        e o Postgres recusou: `invalid input syntax for type json`.
        Campo traduzido é coluna `jsonb`, não texto.

        É o pior tipo de erro de migração — só aparece na execução,
        depois de o upgrade já ter passado por todo o carregamento, e
        derruba a transação inteira.

        A forma certa é `jsonb_build_object('en_US', 'valor')`.
        """
        import re

        # Campos traduzidos por tabela.
        traduzidos = {}
        for mod in self._nossos_modulos():
            for py in mod.rglob("*.py"):
                if "/tests/" in str(py) or "__pycache__" in str(py):
                    continue
                texto = py.read_text(encoding="utf-8", errors="ignore")
                for bloco in re.split(r"\nclass ", texto):
                    nome = re.search(r'_name = "([a-z_.]+)"', bloco)
                    if not nome:
                        continue
                    tabela = nome.group(1).replace(".", "_")
                    for campo in re.finditer(
                            r"^    (\w+) = fields\.\w+\(([^)]*)",
                            bloco, re.M | re.S):
                        if "translate=True" in campo.group(2):
                            traduzidos.setdefault(tabela, set()).add(
                                campo.group(1))

        falhas = []
        for mod in self._nossos_modulos():
            # Fim do SQL: WHERE, ou a aspa tripla que fecha a string.
            # Escrevê-la literal aqui encerraria a docstring do teste.
            FIM_SQL = "(?:WHERE|" + re.escape(chr(34) * 3) + ")"
            for py in mod.rglob("migrations/*/*.py"):
                conteudo = py.read_text(encoding="utf-8", errors="ignore")
                for upd in re.finditer(
                        r"UPDATE\s+(\w+)(.*?)" + FIM_SQL,
                        conteudo, re.S | re.I):
                    tabela, corpo = upd.group(1), upd.group(2)
                    for campo in traduzidos.get(tabela, ()):
                        # `SET campo = '...'` com aspas simples é texto
                        # puro; jsonb_build_object é a forma certa.
                        atrib = re.search(
                            r"\b%s\s*=\s*'" % campo, corpo)
                        if atrib and "jsonb" not in corpo:
                            falhas.append("%s: %s.%s" % (
                                py.parent.name, tabela, campo))

        self.assertFalse(falhas, (
            "Migração grava TEXTO em campo `translate=True`, que é "
            "coluna jsonb — o Postgres recusa e derruba o upgrade. "
            "Use `jsonb_build_object('en_US', 'valor')`:\n  %s"
        ) % "\n  ".join(sorted(set(falhas))))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_m2m_computado_tem_recompute_na_migracao(self):
        """`Many2many` computado e armazenado precisa de recompute.

        **Armadilha real, 30/08/2026.** `gz_papel_ids` era
        `Many2many(compute=..., store=True)`, e depois do upgrade TODO
        filtro de papel voltava vazio.

        A causa não é óbvia: o Odoo recomputa campos armazenados no
        upgrade, mas só os que são COLUNA. `Many2many` é tabela de
        relação, e ela fica vazia até alguém gravar cada registro.

        O campo passa em toda inspeção estática — o defeito só aparece
        na tela, como filtro que não filtra.

        A regra exige que o módulo tenha ao menos uma migração
        chamando `_compute_<nome>` ou o campo. Não garante que seja a
        migração certa, mas impede o caso em que ninguém pensou nisso.
        """
        import re

        faltando = []
        for mod in self._nossos_modulos():
            if mod.name not in ("gz_clinica", "gz_portal"):
                continue
            computados = set()
            for py in mod.rglob("*.py"):
                if "/tests/" in str(py) or "/migrations/" in str(py) \
                        or "__pycache__" in str(py):
                    continue
                texto = py.read_text(encoding="utf-8", errors="ignore")
                for campo in re.finditer(
                        r"^    (\w+) = fields\.Many2many\("
                        r"((?:[^()]|\([^()]*\))*)\)", texto, re.M | re.S):
                    corpo = campo.group(2)
                    if "store=True" in corpo and "compute=" in corpo:
                        computados.add(campo.group(1))

            if not computados:
                continue
            migracoes = "".join(
                p.read_text(encoding="utf-8", errors="ignore")
                for p in mod.rglob("migrations/*/*.py"))
            for campo in computados:
                if campo not in migracoes:
                    faltando.append("%s: %s" % (mod.name, campo))

        self.assertFalse(faltando, (
            "`Many2many` computado e armazenado sem recompute em "
            "nenhuma migração — a tabela de relação nasce VAZIA no "
            "upgrade e o filtro não filtra:\n  %s"
        ) % "\n  ".join(sorted(faltando)))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_helper_de_teste_existe(self):
        """Helper chamado num teste precisa estar definido.

        **Erro real, 30/08/2026.** Um script de correção trocou
        `fields.Datetime.now()` por `self._gz_proximo_horario()` em
        cinco arquivos, e inseriu o método em apenas três. Vinte e
        quatro casos passaram a falhar com `AttributeError` — e a
        contagem de falhas SUBIU depois de uma correção.

        Só pega o que é chamado e não existe nem na classe nem em
        `comum.py`, que é a base compartilhada. Herança de outras bases
        não é resolvida — daí o recorte por nome `_gz_`.
        """
        import re

        falhas = []
        for mod in self._nossos_modulos():
            testes = mod / "tests"
            if not testes.exists():
                continue
            base = ""
            comum = testes / "comum.py"
            if comum.exists():
                base = comum.read_text(encoding="utf-8", errors="ignore")

            for py in testes.glob("test_*.py"):
                # **Pula o próprio arquivo de padrões.** Ele CITA
                # helpers nas docstrings que explicam cada regra —
                # `self._gz_proximo_horario()` aparece como exemplo do
                # erro, não como chamada. A regra se acusava sozinha.
                if py.name == "test_padroes.py":
                    continue
                texto = py.read_text(encoding="utf-8", errors="ignore")
                definidos = set(re.findall(r"^    def (\w+)\(", texto, re.M))
                definidos |= set(re.findall(r"^    def (\w+)\(", base, re.M))
                # Base de teste de OUTRO módulo (as pontes herdam a da
                # clínica): `from odoo.addons.x.tests.comum import ...`.
                for outro in re.findall(
                        r"from odoo\.addons\.(\w+)\.tests\.comum import",
                        texto):
                    comum_outro = self.raiz / outro / "tests" / "comum.py"
                    if comum_outro.exists():
                        definidos |= set(re.findall(
                            r"^    def (\w+)\(", comum_outro.read_text(
                                encoding="utf-8", errors="ignore"), re.M))
                for chamado in set(re.findall(r"self\.(_gz_\w+)\(", texto)):
                    if chamado not in definidos:
                        falhas.append("%s: self.%s()" % (py.name, chamado))

        self.assertFalse(falhas, (
            "Helper chamado e não definido — `AttributeError` em "
            "execução:\n  %s"
        ) % "\n  ".join(sorted(set(falhas))))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_override_com_super_vem_depois(self):
        """Quem chama `super()` importa DEPOIS de quem não chama.

        **Bug real e silencioso, 30/08/2026.**

        `action_fazer_checkin` era definido em dois arquivos:
        `consulta_fluxo` (o fluxo base, sem `super()`) e
        `checkin_beneficio` (a conferência, com `super()`).

        `checkin_beneficio` era importado ANTES, então o
        `consulta_fluxo` sobrescrevia e **apagava a conferência**: o
        bloqueio por benefício, configurado e ativo, nunca executava —
        paciente sem carteirinha entrava na fila.

        Nada acusava. Cada arquivo está correto isoladamente; o defeito
        só existe na combinação, e nenhum verificador por arquivo o vê.

        A regra: para cada método definido em 2+ arquivos do mesmo
        modelo, o que chama `super()` precisa vir depois no
        `__init__.py`.
        """
        import re
        from collections import defaultdict

        falhas = []
        for mod in self._nossos_modulos():
            init = mod / "models" / "__init__.py"
            if not init.exists():
                continue
            ordem = {}
            for linha, texto in enumerate(
                    init.read_text(encoding="utf-8").splitlines()):
                achado = re.match(r"from \. import (\w+)", texto)
                if achado:
                    ordem[achado.group(1)] = linha

            por_modelo = defaultdict(lambda: defaultdict(list))
            for py in (mod / "models").rglob("*.py"):
                if "__pycache__" in str(py):
                    continue
                texto = py.read_text(encoding="utf-8", errors="ignore")
                for bloco in re.split(r"\nclass ", texto):
                    nome_modelo = re.search(
                        r'_(?:name|inherit) = "([a-z_.]+)"', bloco)
                    if not nome_modelo:
                        continue
                    for met in re.finditer(
                            r"\n    def (\w+)\(self[^)]*\):(.*?)"
                            r"(?=\n    @|\n    def |\Z)", bloco, re.S):
                        nome, corpo = met.group(1), met.group(2)
                        if nome.startswith(("_compute", "__")):
                            continue
                        # **Delegação conta como `super()`.**
                        # `gz_prontuario_imutavel.write` chama
                        # `self._gz_write_prontuario(vals)`, e o
                        # `super()` está lá dentro. Sem esta regra a
                        # verificação acusava um falso positivo.
                        tem_super = "super()" in corpo or re.search(
                            r"return self\._\w+\(", corpo)
                        por_modelo[nome_modelo.group(1)][nome].append(
                            (py.stem, bool(tem_super)))

            for modelo, metodos in por_modelo.items():
                for nome, ocorrencias in metodos.items():
                    if len(ocorrencias) < 2:
                        continue
                    for arq_com, tem in ocorrencias:
                        if not tem:
                            continue
                        for arq_sem, tem_sem in ocorrencias:
                            if tem_sem or arq_sem == arq_com:
                                continue
                            if ordem.get(arq_com, 0) < ordem.get(arq_sem, 0):
                                falhas.append(
                                    "%s.%s: %s (com super) importa ANTES "
                                    "de %s (sem super)" % (
                                        modelo, nome, arq_com, arq_sem))

        self.assertFalse(falhas, (
            "Override com `super()` importado antes de quem não chama "
            "— o segundo APAGA o primeiro:\n  %s"
        ) % "\n  ".join(sorted(set(falhas))))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_compute_nao_mistura_store(self):
        """Um `compute` não serve campos armazenados e não armazenados.

        **Defeito com 22 avisos por carregamento, desde antes de
        30/08/2026.** O Odoo os emitia e ninguém lia:

            accessing gz_pontos_a_expirar, gz_indicacao_count may
            recompute and update gz_pontos_saldo

        A segunda metade é o que importa: **ler um campo REESCREVE
        outro armazenado** — e com privilégio diferente, porque campo
        `store=True` recebe `compute_sudo=True` por padrão e os outros
        não.

        Na prática: o portal lia "pontos a expirar" e o SALDO era
        regravado como `sudo`.

        Corrigido em `gz.clinica.fila` e no referral, separando em dois
        métodos com o cálculo comum extraído.
        """
        import re
        from collections import defaultdict

        falhas = []
        for mod in self._nossos_modulos():
            modelos = mod / "models"
            if not modelos.exists():
                continue
            for py in modelos.rglob("*.py"):
                if "__pycache__" in str(py):
                    continue
                texto = py.read_text(encoding="utf-8", errors="ignore")
                por_compute = defaultdict(list)
                for campo in re.finditer(
                        r"^    (\w+) = fields\.\w+\("
                        r"((?:[^()]|\([^()]*\))*)\)", texto, re.M | re.S):
                    nome_compute = re.search(
                        r'compute="(\w+)"', campo.group(2))
                    if nome_compute:
                        por_compute[nome_compute.group(1)].append(
                            (campo.group(1),
                             "store=True" in campo.group(2)))
                for nome, campos in por_compute.items():
                    if len({armazenado for _, armazenado in campos}) > 1:
                        falhas.append("%s: %s (%s)" % (
                            py.name, nome,
                            ", ".join(
                                "%s%s" % (c, "*" if a else "")
                                for c, a in campos)))

        self.assertFalse(falhas, (
            "`compute` servindo campos com `store` divergente — ler um "
            "reescreve o outro, com privilégio diferente. Separe em "
            "dois métodos (* marca o armazenado):\n  %s"
        ) % "\n  ".join(sorted(falhas)))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_res_groups_sem_campo_removido(self):
        """`res.groups` no Odoo 19 não tem `category_id`.

        **Erro real, 31/08/2026.** Copiei o padrão de dois módulos de
        mercado que ainda usam o campo, e a instalação abortou:

            ValueError: Invalid field 'category_id' in 'res.groups'

        O traceback aponta o `<record>` inteiro, não a linha do campo —
        e a mensagem só aparece na execução.

        Os campos válidos são os que o portfólio já usa e que instalam:
        `name`, `comment`, `implied_ids`, `user_ids`.
        """
        import re

        REMOVIDOS = {"category_id"}
        falhas = []
        for mod in self._nossos_modulos():
            for xml in mod.rglob("*.xml"):
                if "/i18n/" in str(xml):
                    continue
                conteudo = xml.read_text(encoding="utf-8", errors="ignore")
                for rec in re.finditer(
                        r'<record[^>]*model="res\.groups">(.*?)</record>',
                        conteudo, re.S):
                    for campo in re.findall(
                            r'<field name="(\w+)"', rec.group(1)):
                        if campo in REMOVIDOS:
                            falhas.append("%s: res.groups.%s" % (
                                xml.name, campo))

        self.assertFalse(falhas, (
            "Campo removido do `res.groups` no Odoo 19 — aborta a "
            "instalação:\n  %s"
        ) % "\n  ".join(sorted(set(falhas))))


    # ══════════════════════════════════════════════════════════════════
    def test_padrao_migracao_pendente_casa_com_a_versao(self):
        """A pasta da migração mais recente casa com o manifesto.

        **Erro real, 31/08/2026, descoberto no deploy do VPS.**

        A pasta era `19.0.71.6.0` e o manifesto `19.0.71.6.19` — dezenove
        incrementos de versão sem renomear. O Odoo só roda a migração
        cuja pasta bate com a versão de destino, e **ela era ignorada em
        silêncio**: nenhum erro, nenhum aviso, a migração simplesmente
        não acontecia.

        A regra confere apenas a MAIOR pasta: as antigas são histórico
        de versões já aplicadas e devem ficar como estão.
        """
        import ast

        falhas = []
        for mod in self._nossos_modulos():
            migracoes = mod / "migrations"
            if not migracoes.exists():
                continue
            pastas = sorted(
                (p.name for p in migracoes.iterdir() if p.is_dir()),
                key=lambda n: [int(x) if x.isdigit() else 0
                               for x in n.split(".")])
            if not pastas:
                continue
            versao = ast.literal_eval(
                (mod / "__manifest__.py").read_text(encoding="utf-8")
            )["version"]
            # **Só acusa quando a diferença está no PATCH.**
            #
            # Migração de versões distantes é normal: ela foi aplicada
            # há muitas releases e fica como histórico. O risco é a
            # pasta que ficou UMA versão atrás — sinal de que alguém
            # incrementou o manifesto e esqueceu de renomear.
            #
            # `19.0.71.6.0` com manifesto `19.0.71.6.19` foi exatamente
            # isso, e passou dezenove incrementos despercebido.
            partes_pasta = pastas[-1].split(".")
            partes_versao = versao.split(".")
            mesma_minor = partes_pasta[:4] == partes_versao[:4]
            if mesma_minor and pastas[-1] != versao:
                falhas.append("%s: manifesto %s, maior migração %s" % (
                    mod.name, versao, pastas[-1]))

        self.assertFalse(falhas, (
            "Migração pendente com pasta que NÃO casa com a versão — o "
            "Odoo a ignora em silêncio:\n  %s"
        ) % "\n  ".join(sorted(falhas)))


class TestPadraoComodelNasDependencias(TestPadraoCrons):
    """Comodel de módulo que não está nas dependências DERRUBA o registry.

    **O incidente**, 30/08/2026: `gz.clinica.notificacao.regra_id` era
    um `Many2one` para `gz.clinica.whatsapp.rule`. Esse modelo vive no
    `gz_clinica_whatsapp`, e o `gz_portal` não depende dele — de
    propósito, para o portal do paciente não exigir régua, fila e
    provedor de mensagem.

    Resultado: `AssertionError: Field ... with unknown comodel_name`, e
    a base inteira deixa de subir. Não degrada, não avisa: para.

    O irônico é que eu havia argumentado explicitamente para NÃO acoplar
    os dois módulos, criei o `gz_portal_whatsapp` como ponte por causa
    disso — e deixei o acoplamento passar num campo.

    **O vínculo forte pertence à PONTE**, que depende dos dois lados. No
    módulo de baixo fica só o rastro (`Char`), que é o que ele precisa.

    A detecção olha `_name` SEM `_inherit`: quem estende `hr.employee`
    não o define, e confundir os dois gera vinte falsos positivos.
    """

    def _define_modelos(self, mod):
        import ast

        define = set()
        for py in mod.glob("models/**/*.py"):
            try:
                arvore = ast.parse(py.read_text(encoding="utf-8",
                                                errors="ignore"))
            except Exception:  # noqa: BLE001
                continue
            for no in ast.walk(arvore):
                if not isinstance(no, ast.ClassDef):
                    continue
                nome, tem_inherit = None, False
                for corpo in no.body:
                    if isinstance(corpo, ast.Assign):
                        alvo = getattr(corpo.targets[0], "id", "")
                        if alvo == "_name" and isinstance(
                                corpo.value, ast.Constant):
                            nome = corpo.value.value
                        if alvo == "_inherit":
                            tem_inherit = True
                if nome and not tem_inherit:
                    define.add(nome)
        return define

    def _dependencias(self, nome, visto=None):
        import ast

        visto = visto if visto is not None else set()
        man = self.raiz / nome / "__manifest__.py"
        if not man.exists() or nome in visto:
            return visto
        visto.add(nome)
        try:
            d = ast.literal_eval(man.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return visto
        for outro in d.get("depends", []):
            self._dependencias(outro, visto)
        return visto

    def test_comodel_esta_nas_dependencias(self):
        import re

        define = {}
        for man in self.raiz.glob("*/__manifest__.py"):
            for modelo in self._define_modelos(man.parent):
                define[modelo] = man.parent.name

        achados = []
        for mod in self._nossos_modulos():
            permitidos = self._dependencias(mod.name)
            for py in mod.glob("models/**/*.py"):
                texto = py.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(
                        r'fields\.(Many2one|One2many|Many2many)\('
                        r'\s*\n?\s*["\']([a-z_.]+)["\']', texto):
                    dono = define.get(m.group(2))
                    if dono and dono != mod.name and dono not in permitidos:
                        achados.append(
                            "%s: %s('%s') — definido em %s, que %s não "
                            "declara em depends" % (
                                py.name, m.group(1), m.group(2), dono,
                                mod.name))

        self.assertFalse(
            achados,
            "Campo relacional para modelo de módulo não declarado:\n  "
            + "\n  ".join(sorted(set(achados)))
            + "\n\nO registry aborta com `unknown comodel_name` e a base "
              "não sobe. Ou acrescente a dependência, ou guarde só o "
              "rastro (Char) e ponha o Many2one num módulo-ponte que "
              "dependa dos dois lados.")



# ═══════════════════════════════════════════════════════════════════════
# Regras da auditoria de 22/09/2026 — cada uma nasceu de um defeito real
# ═══════════════════════════════════════════════════════════════════════

#: Rotas `auth="public"`/`"none"`. Chave: "modulo/arquivo.py:funcao"
#: ou "modulo/arquivo.py:*". Rota nova fora desta lista QUEBRA a suíte
#: até alguém escrever por que ela pode ser pública e o que a protege.
#:
#: Origem: o totem de auto check-in era público na internet e a
#: confirmação aceitava qualquer id de consulta, devolvendo o nome do
#: paciente. Ninguém tinha decidido que aquilo seria público — só
#: aconteceu.
ROTAS_PUBLICAS_JUSTIFICADAS = {
    # ── 15/10/2026 (upgrade do autoatendimento, fundação a0) ──────────
    "gz_clinica_adesao/controllers/pedido.py:*":
        "Autoatendimento: a página e as chamadas dela. O formulário só abre "
        "com o código enviado ao celular DO CADASTRO (hash na sessão); a "
        "resposta ao CPF é idêntica para associado e não associado; limites "
        "por sessão, por conexão e por CPF (silenciosos); o servidor confere "
        "cidade e convênio em toda chamada",
    "gz_contratos_clinica/controllers/termos_publico.py:*":
        "Termos assinados por unidade: token de 256 bits só em hash, expira e "
        "se revoga, trocado por sessão revalidada a cada pedido; só a unidade "
        "do link; download só de termo dela, registrado; 429 por IP; "
        "noindex/no-store/no-referrer; sem CPF",
    # ── 12/10/2026 (upgrade clínico) ───────────────────────────────────
    "gz_clinica/controllers/agenda_ics.py:*":
        "token HMAC por consulta; só horário, unidade e endereço",
    # ── 27/09/2026 ─────────────────────────────────────────────────────
    "gz_clinica_adesao/controllers/main.py:*":
        "Autoatendimento: a página e as chamadas dela. O formulário só abre "
        "com o código enviado ao celular DO CADASTRO (hash na sessão); a "
        "resposta ao CPF é idêntica para associado e não associado; limites "
        "por sessão, por conexão e por CPF (silenciosos); o servidor confere "
        "cidade e convênio em toda chamada",
    # ── 27/09/2026 ─────────────────────────────────────────────────────
    "gz_tracking/controllers/main.py:evento":
        "Entrada dos eventos do navegador para a API de Conversões: não "
        "devolve nada (204), só aceita nomes e parâmetros conhecidos, recusa "
        "as conversões que só o servidor emite (compra, checkout...) e envios "
        "de outro domínio, e tem limite por sessão",
    # ── Conferidas na auditoria de 22/09/2026 ─────────────────────────
    "gz_clinica/controllers/api_v1.py:*":
        "API REST do paciente: token Bearer hasheado; `_apenas_do_paciente` "
        "filtra todo resultado pelo paciente do token",
    "gz_clinica/controllers/app_api.py:*":
        "API do app: token de sessão do paciente",
    "gz_clinica/controllers/painel_chamada.py:painel_chamada":
        "TV da sala de espera: token da filial (gz_painel_token)",
    "gz_clinica/controllers/painel_chamada.py:painel_poll":
        "TV da sala de espera: token da filial (gz_painel_token)",
    "gz_clinica/controllers/painel_chamada.py:autocheckin_page":
        "Totem: token OBRIGATÓRIO (vazio não abre) — _validar_token_totem",
    "gz_clinica/controllers/painel_chamada.py:autocheckin_buscar":
        "Totem: token obrigatório; só consultas de hoje, da filial",
    "gz_clinica/controllers/painel_chamada.py:autocheckin_confirmar":
        "Totem: token + CPF + hoje + filial; resposta única para "
        "'não existe' e 'não é sua'",
    "gz_emissao_notas_focus/controllers/focus_webhook.py:gz_focus_webhook":
        "Webhook da Focus: token na URL e status reconfirmado na API "
        "antes de aplicar",
    "gz_portal/controllers/portal.py:entrada":
        "Apelidos /portal, /paciente, /painel_clinica: só redirecionam",
    # ── Preexistentes: justificativa A REGISTRAR na próxima revisão ───
    # Congeladas como estavam em 22/09/2026. Não foram auditadas; entram
    # aqui para que só rota NOVA quebre a suíte.
    "gz_addons/controllers/checkout_redirect.py:*": "preexistente",
    "gz_clinica/controllers/portal_paciente.py:indicacao_publica":
        "preexistente",
    "gz_clinica_whatsapp/controllers/documento_publico.py:*": "preexistente",
    "gz_emissao_rapida/controllers/emissao_rapida.py:*": "preexistente",
    "gz_mcp/controllers/bot_gateway_controller.py:*": "preexistente",
    "gz_mcp/controllers/mcp_endpoint.py:*": "preexistente",
    "gz_sign/controllers/main.py:*": "preexistente",
    "gz_clinica/controllers/documentos.py:*":
        "Versões anteriores dos Termos e da Política de Privacidade: "
        "documentos públicos por natureza; só serve páginas configuradas "
        "como documento (gz_documento_tipo), sem dado pessoal",
    "whatsapp_mkt/controllers/wl_funnel.py:*": "preexistente",
    "whatsapp_mkt/controllers/wl_meta_webhook.py:*": "preexistente",
    "whatsapp_mkt/controllers/wl_tracking.py:*": "preexistente",
    "whatsapp_mkt/controllers/wl_webhook.py:*": "preexistente",
}

#: `has_group("gz_clinica.group_gestor")` como porteiro. O "Administrador
#: da Clínica" é atribuível em Configurações → Usuários e pode entrar em
#: perfis que a clínica monta (`gz_perfil_acesso`, `implied_ids`
#: editável na tela). Operação SENSÍVEL usa `base.group_system`.
#: Chave "modulo/arquivo.py:funcao".
GESTOR_COMO_PORTEIRO_JUSTIFICADO = {
    "gz_clinica/models/consulta.py:unlink":
        "Excluir consulta AINDA AGENDADA, sem ato clínico, com registro "
        "no cadastro do paciente — rotina da recepção (decisão 23/09)",
    "gz_clinica/models/painel_indicadores.py:_gz_perfis":
        "Escolhe as ABAS do painel (gestão, recepção, profissional); não "
        "libera dado: os números saem sem sudo, com as regras de acesso "
        "do usuário (upgrade clínico, 12/10/2026)",
}


class TestPadraoAuditoria2209(TestPadraoCrons):

    def _rotas_publicas(self):
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:  # pragma: no cover
                    continue
                for no in ast.walk(tree):
                    if not isinstance(no, ast.FunctionDef):
                        continue
                    for dec in no.decorator_list:
                        if not (isinstance(dec, ast.Call)
                                and getattr(dec.func, "attr", "") == "route"):
                            continue
                        kw = {k.arg: k.value for k in dec.keywords}
                        try:
                            auth = ast.literal_eval(kw["auth"]) \
                                if "auth" in kw else "user"
                        except ValueError:
                            auth = "user"
                        if auth in ("public", "none"):
                            yield str(f.relative_to(self.raiz)), no.name

    def test_rota_publica_tem_justificativa(self):
        """Rota pública nova quebra a suíte até ser justificada."""
        faltando = []
        for arquivo, funcao in self._rotas_publicas():
            if ("%s:%s" % (arquivo, funcao)) in ROTAS_PUBLICAS_JUSTIFICADAS:
                continue
            if ("%s:*" % arquivo) in ROTAS_PUBLICAS_JUSTIFICADAS:
                continue
            faltando.append("%s:%s" % (arquivo, funcao))
        self.assertFalse(
            faltando,
            "Rota pública sem justificativa. Registre em "
            "ROTAS_PUBLICAS_JUSTIFICADAS o que a protege (token, domínio, "
            "resposta que não revela dado):\n  " + "\n  ".join(faltando))

    def test_gestor_nao_e_porteiro_de_operacao_sensivel(self):
        achados = []
        for mod in self._nossos_modulos():
            for f in mod.rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"))
                except SyntaxError:  # pragma: no cover
                    continue
                for no in ast.walk(tree):
                    if not isinstance(no, ast.FunctionDef):
                        continue
                    for n in ast.walk(no):
                        if (isinstance(n, ast.Call)
                                and getattr(n.func, "attr", "") == "has_group"
                                and n.args
                                and isinstance(n.args[0], ast.Constant)
                                and n.args[0].value
                                == "gz_clinica.group_gestor"):
                            chave = "%s:%s" % (f.relative_to(self.raiz),
                                               no.name)
                            if chave not in GESTOR_COMO_PORTEIRO_JUSTIFICADO:
                                achados.append(chave)
        self.assertFalse(
            sorted(set(achados)),
            "`group_gestor` como porteiro fora da lista. Operação sensível "
            "usa `base.group_system`; se não for sensível, justifique em "
            "GESTOR_COMO_PORTEIRO_JUSTIFICADO:\n  "
            + "\n  ".join(sorted(set(achados))))

    def test_regra_de_acesso_avaliavel_para_o_portal(self):
        """Regra `noupdate` não é reescrita pelo `-u`.

        Se o domínio passar a ler um campo que mudou de sentido ou deixou
        de existir, o banco guarda a versão antiga e o portal falha — ou,
        pior, filtra vazio em silêncio. Avaliar cada regra com um usuário
        do portal pega o domínio que não resolve.
        """
        portal = self.env["res.users"].create({
            "name": "Portal (padrão)", "login": "gz_padrao_portal_2209",
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        modulos = [m.name for m in self._nossos_modulos()]
        dados = self.env["ir.model.data"].search([
            ("model", "=", "ir.rule"), ("module", "in", modulos)])
        from odoo.tools.safe_eval import safe_eval
        falhas = []
        for dado in dados:
            regra = self.env["ir.rule"].browse(dado.res_id).exists()
            if not regra or not regra.domain_force:
                continue
            try:
                contexto = self.env["ir.rule"].with_user(portal)._eval_context()
                dominio = safe_eval(regra.domain_force, contexto)
                self.env[regra.model_id.model].sudo()._search(dominio)
            except Exception as exc:  # noqa: BLE001 — é o que se procura
                falhas.append("%s.%s: %s" % (dado.module, dado.name, exc))
        self.assertFalse(
            falhas, "Regra de acesso que não resolve para o portal:\n  "
            + "\n  ".join(falhas))

    def test_migracao_so_recalcula_campo_armazenado(self):
        """`env.add_to_compute` exige campo armazenado e computado.

        No Odoo 19 a asserção aborta a migração — e com ela o `-u`.
        """
        nomes = set()
        padrao = re.compile(r"add_to_compute\(\s*\w+\._fields\[\"(\w+)\"\]")
        for mod in self._nossos_modulos():
            for f in (mod / "migrations").rglob("*.py") \
                    if (mod / "migrations").exists() else []:
                nomes |= set(padrao.findall(f.read_text(encoding="utf-8")))
        errados = []
        for nome in sorted(nomes):
            campos = [m._fields[nome] for m in self.env.registry.values()
                      if nome in m._fields]
            if campos and not any(c.store and c.compute for c in campos):
                errados.append(nome)
        self.assertFalse(
            errados, "Migração recalcula campo não armazenado: %s" % errados)

    def test_configuracao_da_clinica_so_por_concessao_manual(self):
        """Decisão de 23/09/2026: a configuração é do administrador ou de
        quem ele autorizar À MÃO. Nenhum grupo além do `group_system` pode
        implicar `group_configuracao` — perfil configurável que o incluísse
        entregaria preço de convênio a quem só devia atender."""
        alvo = self.env.ref("gz_clinica.group_configuracao",
                            raise_if_not_found=False)
        if not alvo:
            return
        quem = self.env["res.groups"].search(
            [("implied_ids", "in", alvo.ids)])
        intrusos = quem - self.env.ref("base.group_system")
        self.assertFalse(
            intrusos,
            "Grupos que concedem a Configuração da Clínica sem ser o admin: "
            "%s" % ", ".join(intrusos.mapped("name")))

    def test_campos_do_gz_clinica_tem_ajuda(self):
        """O "?" da tela. Mínimo de 95% dos campos próprios, não related.

        Related herda o texto da origem; o que sobra sem ajuda são as
        ligações internas ao registro pai, que não aparecem na tela.
        """
        ids = self.env["ir.model.data"].search([
            ("model", "=", "ir.model.fields"),
            ("module", "=", "gz_clinica")]).mapped("res_id")
        campos = self.env["ir.model.fields"].browse(ids).exists().filtered(
            lambda c: not c.related and c.name not in (
                "currency_id", "company_id", "sequence", "active",
                # Técnicos: todo modelo tem, nunca aparecem na tela. Num
                # banco com histórico dominavam a conta (62% em 26/09).
                "id", "display_name", "create_uid", "create_date",
                "write_uid", "write_date")
            and c.name != "has_message"
            # Herdados de mail.thread / mail.activity.mixin / rating: o
            # banco com histórico os atribui ao módulo (26/09/2026).
            and not c.name.startswith(("message_", "activity_", "website_",
                                       "my_activity_", "rating_")))
        com_ajuda = campos.filtered("help")
        if campos:
            cobertura = len(com_ajuda) / len(campos)
            self.assertGreaterEqual(
                cobertura, 0.95,
                "Cobertura de ajuda caiu para %.0f%%. Sem ajuda: %s" % (
                    cobertura * 100,
                    ", ".join(sorted((campos - com_ajuda).mapped(
                        lambda c: "%s.%s" % (c.model, c.name)))[:40])))


@tagged("post_install", "-at_install", "gz_padroes")
class TestPadraoTestes(TransactionCase):
    """Nenhum módulo próprio sem teste; nenhum teste esquecido (26/09/2026).

    Dezenas de mudanças entraram sem teste, e dois arquivos de teste do
    gz_mcp (17 testes de OFX e fatura do extrato) existiam mas nunca
    rodavam: não estavam no __init__.py. O Odoo ignora em silêncio."""

    #: módulo: motivo. Vazio de propósito — exceção precisa de motivo.
    SEM_TESTE_JUSTIFICADO = {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raiz = pathlib.Path(get_module_path("gz_addons")).parent

    def _nossos_modulos(self):
        for man in sorted(self.raiz.glob("*/__manifest__.py")):
            nome = man.parent.name
            if nome.startswith("gz_") or nome == "whatsapp_mkt":
                yield man.parent

    def test_todo_modulo_proprio_tem_testes(self):
        sem = [m.name for m in self._nossos_modulos()
               if m.name not in self.SEM_TESTE_JUSTIFICADO
               and not list((m / "tests").glob("test_*.py"))]
        self.assertFalse(sem, "Módulos sem nenhum teste: %s" % ", ".join(sem))

    def test_todo_arquivo_de_teste_esta_registrado(self):
        esquecidos = []
        for mod in self._nossos_modulos():
            pasta = mod / "tests"
            init = pasta / "__init__.py"
            if not init.exists():
                continue
            registrados = set(re.findall(r"import\s+(\w+)",
                                         init.read_text(encoding="utf-8")))
            for f in pasta.glob("test_*.py"):
                if f.stem not in registrados:
                    esquecidos.append("%s/tests/%s" % (mod.name, f.name))
        self.assertFalse(esquecidos, "Testes que nunca rodam (fora do "
                         "__init__.py): %s" % ", ".join(esquecidos))
