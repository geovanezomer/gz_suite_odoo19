# -*- coding: utf-8 -*-
"""Liberação de acesso pelo próprio assistente, com a pessoa no controle.

A APROVAÇÃO fica no Claude: `acesso_liberar` deve estar como "Needs
approval" nas permissões do conector, e cada chamada mostra o modelo, as
operações e o motivo antes de rodar. O SERVIDOR mantém travas que valem
qualquer que seja essa configuração:

* dados de saúde, tokens, anexos e mensagens nunca são liberados aqui;
* modelos técnicos (ir.*, res.users, res.groups, ai.*) nunca recebem
  escrita — escrita neles é controle total (desligar a lista de liberação,
  executar código por cron ou tela);
* escrita em modelo de negócio expira (7 dias por padrão, 30 no máximo);
* só administrador do sistema libera;
* toda liberação fica no histórico da regra, com o motivo.
"""
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

#: Nunca liberados por ferramenta, nem para leitura (LGPD: dado de saúde,
#: credenciais e conteúdo livre). Se um dia for preciso, a pessoa libera
#: na tela, conscientemente.
GZ_NEVER_ACCESS = frozenset({
    "gz.clinica.consulta", "gz.clinica.consulta.versao",
    # 26/09/2026: qual procedimento foi feito é dado de saúde; reabertura
    # é trilha do prontuário; a mensagem enviada pode levar o preparo dos
    # exames ou o link da receita.
    "gz.clinica.consulta.procedimento", "gz.clinica.consulta.reabertura",
    "gz.clinica.whatsapp.message",
    "gz.clinica.historico.inviolavel", "gz.clinica.triagem",
    "gz.clinica.paciente.doenca", "gz.clinica.paciente.vacina",
    "gz.clinica.prescricao", "gz.clinica.prescricao.item",
    "gz.clinica.exame", "gz.clinica.exame.item",
    "gz.clinica.odontograma", "gz.clinica.odontograma.dente",
    "gz.clinica.atestado", "gz.clinica.estilo.vida",
    "gz.clinica.socioeconomico", "gz.clinica.consentimento",
    "gz.clinica.plano.tratamento", "gz.clinica.plano.tratamento.linha",
    "gz.clinica.paciente.acesso", "gz.clinica.paciente.sessao",
    "gz.clinica.api.auditoria", "gz.clinica.api.idempotencia",
    "gz.clinica.acesso.log", "gz.rh.aso", "gz.rh.vacina",
    "ir.attachment", "mail.message", "res.users.apikeys",
})

#: Prefixos técnicos: leitura sim (diagnóstico), escrita nunca.
GZ_TECNICO = ("ir.", "res.users", "res.groups", "ai.", "base.", "bus.",
              "mail.", "auth", "res.config", "website", "iap.")

OPERACOES = {
    "ler": "allow_read", "read": "allow_read",
    "criar": "allow_create", "create": "allow_create",
    "alterar": "allow_update", "update": "allow_update",
    "excluir": "allow_delete", "delete": "allow_delete",
    "desvincular": "allow_unlink", "unlink": "allow_unlink",
}
ESCRITA = ("allow_create", "allow_update", "allow_delete", "allow_unlink")
NOMES = {"allow_read": "ler", "allow_create": "criar",
         "allow_update": "alterar", "allow_delete": "excluir",
         "allow_unlink": "desvincular"}

#: Chaves de parâmetro com cara de segredo: invisíveis pelo MCP.
SEGREDO = re.compile(
    r"token|secret|senha|password|passwd|api[_.]?key|apikey|chave|private",
    re.IGNORECASE)


class AiToolAccessHistorico(models.Model):
    _inherit = "ai.tool.access"

    gz_motivo = fields.Text(string="Motivo",
                            help="Por que o acesso foi liberado.")
    gz_liberado_por = fields.Many2one("res.users", string="Liberado por",
                                      readonly=True)
    gz_liberado_em = fields.Datetime(string="Liberado em", readonly=True)
    gz_expira_em = fields.Datetime(
        string="Escrita expira em", readonly=True,
        help="Na data, criar/alterar/excluir voltam a ser recusados; a "
             "leitura continua.")
    gz_historico = fields.Text(string="Histórico", readonly=True)

    def _gz_anotar(self, texto):
        agora = fields.Datetime.context_timestamp(
            self, fields.Datetime.now()).strftime("%d/%m/%Y %H:%M")
        for regra in self:
            regra.gz_historico = "%s — %s\n%s" % (
                agora, texto, regra.gz_historico or "")

    @api.model
    def _cron_gz_acesso_expirar(self, limite=200):
        for regra in self.sudo().with_context(active_test=False).search([
                ("gz_expira_em", "!=", False),
                ("gz_expira_em", "<=", fields.Datetime.now())], limit=limite):
            with self.env.cr.savepoint():
                regra.write({campo: False for campo in ESCRITA} | {
                    "gz_expira_em": False})
                regra._gz_anotar(_("escrita expirou; leitura mantida"))


class IrConfigParameterMcp(models.Model):
    """Segredos invisíveis para o MCP, por qualquer ferramenta.

    O ponto é o modelo, não cada ferramenta: busca, agrupamento, análise e
    leitura por id passam por aqui. Fora do MCP, nada muda."""
    _inherit = "ir.config_parameter"

    def _gz_leitura_pelo_mcp(self):
        # Só a leitura EM NOME DO USUÁRIO (as ferramentas genéricas rodam com
        # with_user). Código interno roda como sistema e usa set_param, que
        # busca a chave antes de gravar: filtrar ali criaria duplicata.
        return self.env.context.get("mcp_user_id") and not self.env.su

    @api.model
    def _search(self, domain, *args, **kwargs):
        if self._gz_leitura_pelo_mcp():
            for termo in ("token", "secret", "senha", "password", "passwd",
                          "api_key", "api.key", "apikey", "chave",
                          "private"):
                domain = list(domain) + [("key", "not ilike", termo)]
        return super()._search(domain, *args, **kwargs)

    def read(self, fields=None, load="_classic_read"):
        dados = super().read(fields, load)
        if self._gz_leitura_pelo_mcp():
            for linha in dados:
                if "value" in linha and SEGREDO.search(linha.get("key") or ""):
                    linha["value"] = "*** oculto ***"
        return dados


class AiToolAcessos(models.Model):
    _inherit = "ai.tool"

    def _gz_exigir_admin(self):
        usuario = self.env["res.users"].browse(self._effective_uid())
        if not usuario.has_group("base.group_system"):
            raise UserError(_("Só um administrador do sistema libera ou "
                              "revoga acessos."))
        return usuario

    def _gz_operacoes(self, lista, padrao=None):
        lista = lista or padrao or []
        if isinstance(lista, str):
            lista = [p.strip() for p in lista.split(",")]
        campos = []
        for op in lista:
            campo = OPERACOES.get((op or "").lower())
            if not campo:
                raise UserError(_("Operação desconhecida: %s. Use ler, "
                                  "criar, alterar, excluir ou desvincular.")
                                % op)
            campos.append(campo)
        return list(dict.fromkeys(campos))

    def _gz_regra(self, nome):
        return self.env["ai.tool.access"].sudo().with_context(
            active_test=False).search([("model_name", "=", nome)], limit=1)

    @staticmethod
    def _gz_resumo(regra):
        return {
            "modelo": regra.model_name,
            "ativo": regra.active,
            "operacoes": [NOMES[c] for c in NOMES if regra[c]],
            "escrita_expira_em": fields.Datetime.to_string(
                regra.gz_expira_em) if regra.gz_expira_em else None,
            "motivo": regra.gz_motivo or "",
        }

    @gz_mcp_tool("acessos_consultar")
    def _gz_acessos_consultar(self, params):
        """O que está liberado — para não descobrir tentando."""
        filtro = (params.get("filtro") or "").strip()
        dominio = [("active", "=", True)]
        if filtro:
            dominio.append(("model_name", "ilike", filtro))
        regras = self.env["ai.tool.access"].sudo().search(dominio)
        return {
            "sucesso": True,
            "liberados": [self._gz_resumo(r) for r in regras],
            "nunca_liberaveis_pela_ferramenta": sorted(GZ_NEVER_ACCESS),
            "escrita_nunca_liberada_em": list(GZ_TECNICO) + sorted(
                self.env["ai.tool.access"].GZ_NEVER_WRITE),
        }

    @gz_mcp_tool("acesso_liberar")
    def _gz_acesso_liberar(self, params):
        usuario = self._gz_exigir_admin()
        nome = (params.get("modelo") or "").strip()
        motivo = (params.get("motivo") or "").strip()
        if len(motivo) < 10:
            raise UserError(_("Explique o motivo (pelo menos uma frase): ele "
                              "fica no histórico da liberação."))
        modelo = self.env["ir.model"].sudo().search([("model", "=", nome)],
                                                    limit=1)
        if not modelo:
            parecidos = self.env["ir.model"].sudo().search(
                [("model", "ilike", nome.split(".")[-1] or nome)], limit=5)
            raise UserError(_("O modelo \"%(n)s\" não existe nesta base.%(p)s")
                            % {"n": nome, "p": (_(" Parecidos: %s.") % ", ".join(
                                parecidos.mapped("model"))) if parecidos else ""})
        if nome in GZ_NEVER_ACCESS:
            raise UserError(_(
                "%s guarda dado de saúde, credencial ou conteúdo sensível e "
                "não é liberado por ferramenta. Se for mesmo necessário, o "
                "administrador libera na tela, em MCP → Regras de acesso.")
                % nome)
        campos = self._gz_operacoes(params.get("operacoes"), ["ler"])
        escrita = [c for c in campos if c in ESCRITA]
        protegido = nome.startswith(GZ_TECNICO) or nome in self.env[
            "ai.tool.access"].GZ_NEVER_WRITE
        if escrita and protegido:
            raise UserError(_(
                "%s é modelo técnico: leitura pode, escrita nunca pela "
                "ferramenta (daria controle sobre o próprio sistema).") % nome)
        dias = int(params.get("dias") or 7)
        dias = max(1, min(dias, 30))
        regra = self._gz_regra(nome)
        vals = {c: True for c in campos}
        vals.update({"active": True, "gz_motivo": motivo,
                     "gz_liberado_por": usuario.id,
                     "gz_liberado_em": fields.Datetime.now()})
        if escrita:
            expira = fields.Datetime.now() + timedelta(days=dias)
            if not regra.gz_expira_em or regra.gz_expira_em < expira:
                vals["gz_expira_em"] = expira
        if regra:
            regra.write(vals)
        else:
            regra = self.env["ai.tool.access"].sudo().create(
                dict(vals, model_id=modelo.id,
                     allow_read="allow_read" in campos))
        regra._gz_anotar(_("%(u)s liberou %(o)s: %(m)s") % {
            "u": usuario.name, "o": ", ".join(NOMES[c] for c in campos),
            "m": motivo})
        return dict(self._gz_resumo(regra), sucesso=True)

    @gz_mcp_tool("acesso_revogar")
    def _gz_acesso_revogar(self, params):
        usuario = self._gz_exigir_admin()
        nome = (params.get("modelo") or "").strip()
        regra = self._gz_regra(nome)
        if not regra:
            raise UserError(_("Não há liberação para %s.") % nome)
        campos = self._gz_operacoes(params.get("operacoes"), list(NOMES.values()))
        regra.write({c: False for c in campos})
        if not any(regra[c] for c in NOMES):
            regra.write({"active": False, "gz_expira_em": False})
        elif not any(regra[c] for c in ESCRITA):
            regra.gz_expira_em = False
        regra._gz_anotar(_("%(u)s revogou %(o)s") % {
            "u": usuario.name, "o": ", ".join(NOMES[c] for c in campos)})
        return dict(self._gz_resumo(regra), sucesso=True)
