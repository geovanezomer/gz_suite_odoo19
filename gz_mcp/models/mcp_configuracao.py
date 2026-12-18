# -*- coding: utf-8 -*-
"""Configuração do Odoo pelo MCP.

**O que isto resolve.** As 66 ferramentas existentes movem DADO —
lançam nota, conciliam extrato, criam registro. Nenhuma configura o
sistema.

E configurar é justamente o trabalho de carga inicial: ligar o
faturamento, definir o diário padrão, escolher a lista de preços,
instalar um módulo que faltou.

Por que `res.config.settings` não funciona com `create_record`
--------------------------------------------------------------

É um modelo **transiente**, e gravar nele não configura nada: o valor
só se espalha quando `execute()` roda, distribuindo para
`ir.config_parameter`, `res.company` e os campos dos módulos.

Um `create_record` ali criaria um registro que ninguém aplica — e o
efeito seria zero, em silêncio. Daí a ferramenta própria.
"""
import logging

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolConfiguracao(models.Model):
    """Herda `ai.tool`, como os demais módulos de ferramentas.

    Modelo próprio não serviria: o despacho procura o handler EM
    `ai.tool`, pelo `_GZ_BUILTIN_TOOLS`.
    """

    _inherit = "ai.tool"

    # ── Módulos que podem ser instalados pelo MCP ────────────────────
    #
    # Allow-list explícita, e não uma regra do tipo "qualquer um que
    # comece com gz_".
    #
    # Instalar módulo é a operação mais perigosa daqui: roda migração,
    # cria tabela, e **não tem desinstalação limpa** — o Odoo remove os
    # modelos mas deixa rastro em `ir_model_data` e colunas órfãs.
    #
    # Uma lista que alguém precisa editar de propósito é a diferença
    # entre "instalei o que faltava" e "instalei o e-commerce inteiro
    # por engano numa clínica".
    _GZ_MODULOS_PERMITIDOS = (
        "commission_oca", "account_commission_oca",
        "sale_commission_oca", "sale_commission_oca_product_criteria",
        "hr", "hr_contract", "sale_management", "account",
        "product", "stock", "purchase",
    )

    def _gz_exigir_administrador(self, acao):
        """Só o administrador de configurações passa.

        Estas ferramentas mudam o SISTEMA, não dado: ligam faturamento,
        instalam módulo, criam usuário. `base.group_system` é quem faz
        isso pela tela, e o MCP não pode ser um caminho mais frouxo que
        a tela.

        O gateway é chamado de fora do Odoo — a guarda aqui é a última.
        """
        if not self.env.user.has_group("base.group_system"):
            raise UserError(_(
                "%(acao)s exige o grupo 'Configurações' "
                "(base.group_system).\n\nQuem pediu: %(quem)s"
            ) % {"acao": acao, "quem": self.env.user.display_name})

    # ── 1. Ler a configuração ────────────────────────────────────────

    @gz_mcp_tool('configuracao_ler')
    def gz_configuracao_ler(self, params=None):
        """O que está configurado hoje, com os nomes técnicos.

        Devolve os campos de `res.config.settings` com valor atual —
        que é o que permite responder "o financeiro está ligado?" sem
        abrir a tela.

        `grupo` filtra por prefixo: `gz_` traz só o nosso, `sale_` o de
        vendas. Sem ele, o retorno é grande e estoura o contexto.
        """
        params = params or {}
        prefixo = (params.get("grupo") or "").strip()
        empresa_id = params.get("company_id")

        Settings = self.env["res.config.settings"]
        empresa = (self.env["res.company"].browse(empresa_id)
                   if empresa_id else self.env.company)

        # `default_get` devolve os valores VIGENTES, não os padrões de
        # fábrica: é assim que a tela de configuração se abre já
        # preenchida.
        nomes = [
            n for n, f in Settings._fields.items()
            if not n.startswith("_")
            and f.store is not True
            or n.startswith(("gz_", "module_", "group_"))
        ]
        if prefixo:
            nomes = [n for n in nomes if n.startswith(prefixo)]
        if not nomes:
            return {
                "empresa": empresa.display_name,
                "campos": {},
                "aviso": _(
                    "Nenhum campo com o prefixo '%s'. Chame sem 'grupo' "
                    "para ver os disponíveis."
                ) % prefixo,
            }

        try:
            valores = Settings.with_company(empresa).default_get(nomes)
        except Exception as erro:  # noqa: BLE001
            _logger.exception("GZ MCP: falha ao ler a configuração")
            raise UserError(_(
                "Não foi possível ler a configuração: %s"
            ) % erro) from erro

        campos = {}
        # Só os PEDIDOS (26/09/2026): o `default_get` das configurações
        # devolve todos os valores vigentes, e o filtro por `grupo` vinha
        # com 37 campos — cores do tema, 2FA — para um prefixo de três.
        pedidos = set(nomes)
        for nome in sorted(n for n in valores if n in pedidos):
            campo = Settings._fields.get(nome)
            if not campo:
                continue
            campos[nome] = {
                "valor": valores[nome],
                "rotulo": campo.string,
                "tipo": campo.type,
            }
            if campo.type == "selection":
                campos[nome]["opcoes"] = [
                    v for v, _r in (campo.selection or [])
                ] if not callable(campo.selection) else "dinâmica"

        return {
            "empresa": empresa.display_name,
            "total": len(campos),
            "campos": campos,
        }

    # ── 2. Definir a configuração ────────────────────────────────────

    @gz_mcp_tool('configuracao_definir')
    def gz_configuracao_definir(self, params=None):
        """Aplica valores de configuração, pelo caminho oficial.

        Cria o `res.config.settings`, grava e chama `execute()` — que é
        o que faz o valor chegar em `ir.config_parameter`, `res.company`
        e nos campos dos módulos.

        **Instala módulo quando o campo é `module_*`.** Isso é
        comportamento nativo do Odoo, não meu: marcar
        `module_account_accountant` INSTALA o módulo. A ferramenta
        avisa antes, no retorno.
        """
        params = params or {}
        self._gz_exigir_administrador(_("Alterar a configuração"))
        valores = params.get("valores") or {}
        if not valores:
            raise UserError(_(
                "Informe 'valores' — um dicionário campo: valor.\n\n"
                "Use gz_configuracao_ler para descobrir os nomes."
            ))

        Settings = self.env["res.config.settings"]
        desconhecidos = [n for n in valores if n not in Settings._fields]
        if desconhecidos:
            raise UserError(_(
                "Campos inexistentes em res.config.settings: %(campos)s\n\n"
                "Use gz_configuracao_ler para conferir os nomes técnicos."
            ) % {"campos": ", ".join(sorted(desconhecidos))})

        empresa_id = params.get("company_id")
        empresa = (self.env["res.company"].browse(empresa_id)
                   if empresa_id else self.env.company)
        # RT27 E12: só uma empresa do próprio usuário (o botão da reforma passa por aqui).
        if empresa not in self.env.user.company_ids:
            raise UserError(_(
                "A empresa %(e)s não está entre as empresas de %(u)s. Nada foi gravado."
            ) % {"e": empresa_id, "u": self.env.user.display_name})

        # RT27 fase 1: a Reforma 2027 não liga em silêncio. `gz_rt_ativo` vai em DUAS FASES
        # (gz.mcp.plano: prévia + token), pelo dono `res.company._gz_rt_previa/_gz_rt_ligar`.
        if "gz_rt_ativo" in valores:
            return self._gz_configuracao_reforma(empresa, valores, params.get("token"))

        # `module_*` marcado INSTALA o módulo — e isso demora, roda
        # migração e não tem volta limpa. Quem chama precisa saber.
        instalacoes = [
            n for n, v in valores.items()
            if n.startswith("module_") and v
        ]
        if instalacoes and not params.get("confirmar_instalacao"):
            raise UserError(_(
                "Estes campos INSTALAM módulos: %(campos)s\n\n"
                "Instalação roda migração e não tem desinstalação "
                "limpa. Chame de novo com confirmar_instalacao=true "
                "se for isso mesmo."
            ) % {"campos": ", ".join(sorted(instalacoes))})

        registro = Settings.with_company(empresa).create(valores)
        registro.execute()

        _logger.info(
            "GZ MCP: configuração aplicada em %s por %s — %s",
            empresa.display_name, self.env.user.display_name,
            ", ".join(sorted(valores)))

        # Relê para devolver o que ficou de fato: o `execute()` pode
        # normalizar valores, e mostrar o que foi PEDIDO em vez do que
        # ficou esconderia a diferença.
        conferencia = self.gz_configuracao_ler({
            "company_id": empresa.id,
        })
        aplicados = {
            n: conferencia["campos"].get(n, {}).get("valor")
            for n in valores
        }
        return {
            "empresa": empresa.display_name,
            "pedido": valores,
            "aplicado": aplicados,
            "modulos_instalados": instalacoes or None,
        }

    def _gz_configuracao_reforma(self, empresa, valores, token=None):
        """Ligar/desligar a Reforma Tributária 2027 pelo MCP — adaptador fino, em duas fases.

        Fase 1 (sem ``token``): devolve a prévia do dono (``_gz_rt_previa``: o que será
        reaproveitado, criado ou corrigido) e um token (``gz.mcp.plano``); nada é gravado.
        Fase 2 (com o ``token``): ``_gz_rt_ligar(assinatura)`` — recusa se a situação mudou desde
        a prévia — ou ``_gz_rt_desligar``. Mesma regra da tela: a tela abre a prévia e confirma.
        """
        if set(valores) != {"gz_rt_ativo"}:
            raise UserError(_(
                "gz_rt_ativo vai sozinho numa chamada (prévia e confirmação próprias). Grave os "
                "demais campos em outra chamada. Nada foi gravado."))
        ligar = bool(valores["gz_rt_ativo"])
        operacao = "reforma_ligar" if ligar else "reforma_desligar"
        empresa_su = empresa.sudo()
        if not token:
            if ligar:
                previa = empresa._gz_rt_previa()
                if previa["bloqueios"]:
                    return {"plano": False, "empresa": empresa.display_name,
                            "bloqueios": previa["bloqueios"], "nada_foi_gravado": True}
                itens = [i["texto"] for i in previa["itens"]]
                guardar = {"assinatura": previa["assinatura"]}
            else:
                itens = [_("Desligar a Reforma Tributária 2027: as próximas notas voltam à "
                           "regra de 2026; nada é apagado e religar reaproveita as mesmas "
                           "contas e impostos.")]
                guardar = {}
            plano = self.env["gz.mcp.plano"].gz_criar(
                operacao=operacao, modelo="res.company", res_ids=[empresa.id],
                valores=guardar, resumo=_("%(o)s em %(e)s") % {
                    "o": operacao, "e": empresa.name})
            return {
                "plano": True, "empresa": empresa.display_name,
                "ligada_agora": empresa_su.gz_rt_ativo, "previa": itens,
                "token": plano.token, "expira_em": plano.expira_em, "nada_foi_gravado": True,
                "proximo_passo": _("Mostre a prévia ao dono. Com o 'sim' dele, chame de novo "
                                   "com o mesmo company_id, os mesmos valores e este token."),
            }
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao=operacao, modelo="res.company")
        if plano.gz_ids != [empresa.id]:
            raise UserError(_("Este token é de outra empresa. Nada foi gravado."))
        if ligar:
            empresa._gz_rt_ligar(assinatura=plano.gz_valores.get("assinatura"))
        else:
            empresa._gz_rt_desligar()
        resultado = {"aplicado": True, "empresa": empresa.display_name,
                     "gz_rt_ativo": empresa_su.gz_rt_ativo}
        plano.gz_marcar_aplicado(resultado)
        _logger.info("GZ MCP: %s em %s por %s", operacao, empresa.display_name,
                     self.env.user.display_name)
        return resultado

    # ── 3. O que falta configurar ────────────────────────────────────

    @gz_mcp_tool('configuracao_pendente')
    def gz_configuracao_pendente(self, params=None):
        """Responde 'o que falta para operar?'.

        Cada verificação nasceu de um problema real — não de uma lista
        teórica do que seria bom ter. É a diferença entre um relatório
        que a pessoa lê e um que ela aprende a ignorar.
        """
        params = params or {}

        # CONSOLIDADO: a pergunta de implantação quase nunca é sobre uma
        # empresa — é "o grupo inteiro está pronto?". Rodar cinco vezes
        # e comparar à mão é onde o item some. Aqui cada empresa é
        # verificada isoladamente e o retorno traz a quebra.
        if params.get("consolidado") or params.get("company_ids"):
            alvos = (self.env["res.company"].browse(params["company_ids"])
                     if params.get("company_ids")
                     else self.env.user.company_ids)
            por_empresa, total, impedem = [], 0, 0
            for c in alvos:
                r = self.gz_configuracao_pendente({"company_id": c.id})
                por_empresa.append(r)
                total += r["total"]
                impedem += r["impedem_operar"]
            prontas = [r["empresa"] for r in por_empresa
                       if not r["impedem_operar"]]
            return {
                "consolidado": True,
                "empresas": len(alvos),
                "total": total,
                "impedem_operar": impedem,
                "prontas_para_operar": prontas,
                "por_empresa": por_empresa,
                "resumo": _(
                    "%(p)s de %(e)s empresa(s) prontas para operar. "
                    "%(t)s pendência(s) no grupo, %(i)s impedem."
                ) % {"p": len(prontas), "e": len(alvos),
                     "t": total, "i": impedem},
            }

        empresa = (self.env["res.company"].browse(params["company_id"])
                   if params.get("company_id") else self.env.company)

        # B2 (0811r): a REGRA mora nos módulos donos (gz_emissao_notas_focus, gz_financeiro_br,
        # gz_clinica, gz_addons), somada no ponto `res.company._gz_pendencias()` do gz_base — o
        # mesmo que a tela "O que falta configurar" lê. O gateway só traduz para o formato da
        # ferramenta (área, o que, onde, gravidade), sem acrescentar nem tirar verificação.
        pendencias = [{
            "area": p["area"], "o_que": p["texto"],
            "onde": p["onde"], "gravidade": p["gravidade"],
        } for p in empresa._gz_pendencias_lista()]

        impedem = [p for p in pendencias if p["gravidade"] == "impede"]
        atrapalham = [p for p in pendencias if p["gravidade"] != "impede"]
        return {
            "empresa": empresa.display_name,
            "total": len(pendencias),
            "impedem_operar": len(impedem),
            # Separadas na resposta, e não só marcadas: lista corrida de
            # quinze itens com um campo `gravidade` no meio é lista que
            # se lê na diagonal. O que impede precisa estar sozinho.
            "impedem": impedem,
            "atrapalham": atrapalham,
            "pendencias": pendencias,
            "resumo": (
                _("Nada pendente — a base está configurada.")
                if not pendencias else
                _("%(t)s pendência(s), %(i)s impedem operar.")
                % {"t": len(pendencias), "i": len(impedem)}
            ),
        }

    # ── 4. Instalar módulo ───────────────────────────────────────────

    @gz_mcp_tool('modulo_instalar')
    def gz_modulo_instalar(self, params=None):
        """Instala um módulo da allow-list.

        **A operação mais perigosa daqui.** Roda migração, cria tabela,
        e a desinstalação do Odoo não é limpa — remove os modelos mas
        deixa rastro em `ir_model_data` e colunas órfãs.

        Por isso: allow-list explícita, confirmação obrigatória, e um
        modo `simular` que mostra o que seria instalado (incluindo as
        dependências) sem fazer nada.
        """
        params = params or {}
        self._gz_exigir_administrador(_("Instalar módulo"))
        nome = (params.get("modulo") or "").strip()
        if not nome:
            raise UserError(_("Informe 'modulo'."))

        if nome not in self._GZ_MODULOS_PERMITIDOS:
            raise UserError(_(
                "O módulo '%(m)s' não está na lista permitida.\n\n"
                "Permitidos: %(lista)s\n\n"
                "A lista é curta de propósito: instalação não tem volta "
                "limpa, e um engano aqui custa uma restauração de "
                "backup."
            ) % {"m": nome,
                 "lista": ", ".join(sorted(self._GZ_MODULOS_PERMITIDOS))})

        Modulo = self.env["ir.module.module"].sudo()
        registro = Modulo.search([("name", "=", nome)], limit=1)
        if not registro:
            raise UserError(_(
                "Módulo '%s' não existe nesta instalação. Confira se a "
                "pasta está no addons path."
            ) % nome)

        if registro.state == "installed":
            return {"modulo": nome, "estado": "já instalado",
                    "acao": None}

        # O que viria junto.
        dependencias = registro.dependencies_id.mapped("name")
        a_instalar = Modulo.search([
            ("name", "in", dependencias),
            ("state", "!=", "installed"),
        ]).mapped("name")

        if not params.get("confirmar"):
            return {
                "modulo": nome,
                "estado_atual": registro.state,
                "instalaria_junto": a_instalar or None,
                "acao": "SIMULACAO",
                "aviso": _(
                    "Nada foi instalado. Chame de novo com "
                    "confirmar=true.\n\nInstalação roda migração e não "
                    "tem desinstalação limpa — faça backup antes."
                ),
            }

        _logger.warning(
            "GZ MCP: instalando o módulo %s a pedido de %s",
            nome, self.env.user.display_name)
        registro.button_immediate_install()
        registro.invalidate_recordset()
        return {
            "modulo": nome,
            "estado": registro.state,
            "instalados_junto": a_instalar or None,
            "acao": "INSTALADO",
        }

    # ── 5. Criar usuário ─────────────────────────────────────────────

    @gz_mcp_tool('usuario_criar')
    def gz_usuario_criar(self, params=None):
        """Cria usuário interno e aplica o perfil da clínica.

        Dois passos que hoje são duas telas: criar em Configurações →
        Usuários, e depois abrir o assistente de perfil.

        **Não define senha.** O usuário nasce com convite por e-mail —
        senha trafegando por aqui ficaria no histórico da conversa, e
        histórico de conversa não é cofre.
        """
        params = params or {}
        nome = (params.get("nome") or "").strip()
        login = (params.get("login") or "").strip()
        if not nome or not login:
            raise UserError(_("Informe 'nome' e 'login' (o e-mail)."))

        # QUEM PEDE precisa poder criar usuário.
        #
        # A primeira versão usava `sudo()` direto — e criar usuário é a
        # operação que mais concede poder no Odoo. Sem esta guarda,
        # qualquer um com acesso ao MCP criaria contas, e o gateway é
        # chamado de fora.
        self._gz_exigir_administrador(_("Criar usuário"))

        # `sudo()` DEPOIS da guarda: `res.users.create` precisa de
        # privilégio para escrever em `res.groups` e `res.partner`, e o
        # gestor de ERP tem o direito mas nem sempre a ACL fina.
        Users = self.env["res.users"].sudo()
        if Users.with_context(active_test=False).search_count(
                [("login", "=", login)]):
            raise UserError(_(
                "Já existe usuário com o login '%s'."
            ) % login)

        empresa_id = params.get("company_id") or self.env.company.id
        usuario = Users.create({
            "name": nome,
            "login": login,
            "company_id": empresa_id,
            "company_ids": [(4, empresa_id)],
        })

        perfil = params.get("perfil")
        aplicado = None
        if perfil:
            Wizard = self.env.get("gz.clinica.perfil.acesso.wizard")
            if Wizard is None:
                raise UserError(_(
                    "O módulo da clínica não está instalado; o perfil "
                    "'%s' não pode ser aplicado."
                ) % perfil)
            try:
                Wizard.sudo().create({
                    "user_id": usuario.id, "perfil": perfil,
                }).action_aplicar()
                aplicado = perfil
            except Exception as erro:  # noqa: BLE001
                # O usuário JÁ existe. Falhar aqui e deixar o erro subir
                # daria a impressão de que nada aconteceu — e a próxima
                # tentativa esbarraria no login duplicado.
                _logger.exception(
                    "GZ MCP: usuário %s criado, mas o perfil falhou",
                    login)
                return {
                    "usuario_id": usuario.id,
                    "login": login,
                    "perfil_aplicado": None,
                    "aviso": _(
                        "O usuário foi criado, mas o perfil '%(p)s' "
                        "falhou: %(e)s\n\nAplique pelo assistente em "
                        "Clínica → Configuração → Perfis de Acesso."
                    ) % {"p": perfil, "e": erro},
                }

        return {
            "usuario_id": usuario.id,
            "login": login,
            "perfil_aplicado": aplicado,
            "proximo_passo": _(
                "O usuário não tem senha. Envie o convite em "
                "Configurações → Usuários → Enviar convite por e-mail."
            ),
        }
