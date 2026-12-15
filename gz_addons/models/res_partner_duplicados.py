# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Prevenção de contatos duplicados.

Estratégia
----------
Em vez de comparar os valores crus (que nunca batem: "48 99999-1234" é o
mesmo número que "+55 48 9 9999-1234", e "Joao@X.com" é o mesmo e-mail que
"joao@x.com"), o módulo mantém campos NORMALIZADOS, armazenados e indexados:

    gz_email_norm   minúsculas, sem espaços
    gz_fone_norm    só dígitos, DDD + últimos 8 dígitos (formato BR)
    gz_doc_norm     CPF/CNPJ só com dígitos
    gz_nome_norm    maiúsculas, sem acentos e sem pontuação

A busca de duplicados é feita sobre esses campos — um índice B-tree por
chave, comparação por igualdade. É O(log n) por chave, e não uma varredura
por campo por registro.

Modos de operação (Configurações → Contatos → Contatos duplicados):

    aviso     (padrão) avisa no formulário enquanto o usuário digita, via
              onchange, e não impede o salvamento.
    bloquear  além do aviso, recusa create/write com ValidationError.

O modo "aviso" é o padrão de propósito: bloqueio duro quebra importações,
integrações e o cadastro legítimo de filiais que compartilham telefone.
"""
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Chaves fortes: identificam a pessoa. Podem bloquear.
CHAVES_FORTES = ("gz_doc_norm", "gz_email_norm", "gz_fone_norm")
# Chave fraca: homônimos são comuns. Só avisa, nunca bloqueia.
CHAVE_FRACA = "gz_nome_norm"

ROTULOS = {
    "gz_doc_norm": "CPF/CNPJ",
    "gz_email_norm": "E-mail",
    "gz_fone_norm": "Telefone",
    "gz_nome_norm": "Nome",
}

# Campo de origem de cada chave normalizada
ORIGEM = {
    "gz_doc_norm": "vat",
    "gz_email_norm": "email",
    "gz_fone_norm": "phone",
    "gz_nome_norm": "name",
}


# ─────────────────────────────────────────────────────────────────────────
# Normalizadores
# ─────────────────────────────────────────────────────────────────────────

def normalizar_email(valor):
    """joao@x.com  ←  ' Joao@X.COM '"""
    return (valor or "").strip().lower() or False


def normalizar_documento(valor):
    """Só dígitos. 12.345.678/0001-95 → 12345678000195"""
    digitos = re.sub(r"\D", "", valor or "")
    return digitos or False


def normalizar_telefone(valor):
    """Chave canônica de telefone brasileiro.

    Remove o país (55), o zero de operadora e o nono dígito, reduzindo a
    DDD + 8 dígitos finais. Assim '(48) 3433-4433', '48 99999-1234' e
    '+55 48 9 9999-1234' produzem chaves comparáveis entre si.

    Números com DDI diferente de 55 são mantidos com os 11 dígitos finais.
    """
    digitos = re.sub(r"\D", "", valor or "")
    if not digitos:
        return False
    digitos = digitos.lstrip("0")
    if digitos.startswith("55") and len(digitos) >= 12:
        digitos = digitos[2:]
    if len(digitos) in (10, 11):
        # DDD + assinante; corta o nono dígito para casar formatos antigos
        return digitos[:2] + digitos[2:][-8:]
    return digitos[-11:]


def normalizar_nome(valor):
    """JOAO DA SILVA  ←  'João  da Silva.'"""
    texto = (valor or "").strip()
    if not texto:
        return False
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^\w\s]", " ", texto, flags=re.UNICODE)
    texto = re.sub(r"\s+", " ", texto).strip().upper()
    return texto or False


NORMALIZADORES = {
    "gz_doc_norm": normalizar_documento,
    "gz_email_norm": normalizar_email,
    "gz_fone_norm": normalizar_telefone,
    "gz_nome_norm": normalizar_nome,
}


class ResPartner(models.Model):
    _inherit = "res.partner"

    # ── Chaves normalizadas ──────────────────────────────────────────
    gz_doc_norm = fields.Char(
        string="CPF/CNPJ (normalizado)", compute="_compute_gz_chaves",
        store=True, index="btree", copy=False,
    )
    gz_email_norm = fields.Char(
        string="E-mail (normalizado)", compute="_compute_gz_chaves",
        store=True, index="btree", copy=False,
    )
    gz_fone_norm = fields.Char(
        string="Telefone (normalizado)", compute="_compute_gz_chaves",
        store=True, index="btree", copy=False,
    )
    gz_nome_norm = fields.Char(
        string="Nome (normalizado)", compute="_compute_gz_chaves",
        store=True, index="btree", copy=False,
    )

    @api.depends("vat", "email", "phone", "name")
    def _compute_gz_chaves(self):
        for parceiro in self:
            parceiro.gz_doc_norm = normalizar_documento(parceiro.vat)
            parceiro.gz_email_norm = normalizar_email(parceiro.email)
            parceiro.gz_fone_norm = normalizar_telefone(parceiro.phone)
            parceiro.gz_nome_norm = normalizar_nome(parceiro.name)

    # ── Configuração ─────────────────────────────────────────────────

    @api.model
    def _gz_dup_config(self):
        """Lê as opções de Configurações uma única vez por chamada."""
        param = self.env["ir.config_parameter"].sudo()
        obter = param.get_param
        chaves = [c.strip() for c in (obter("gz_addons.dup_chaves") or "").split(",") if c.strip()]
        if not chaves:
            chaves = ["gz_doc_norm", "gz_email_norm", "gz_fone_norm"]
        return {
            "ativo": obter("gz_addons.dup_ativo") in ("True", "true", "1"),
            "modo": obter("gz_addons.dup_modo") or "aviso",
            "chaves": chaves,
            "incluir_arquivados": obter("gz_addons.dup_incluir_arquivados") in ("True", "true", "1"),
            "ignorar_filhos": obter("gz_addons.dup_ignorar_filhos") not in ("False", "false", "0"),
            "por_empresa": obter("gz_addons.dup_por_empresa") in ("True", "true", "1"),
        }

    def _gz_dup_dispensado(self):
        """Situações em que a checagem não deve rodar."""
        ctx = self.env.context
        return bool(
            ctx.get("gz_pular_dup")
            or ctx.get("install_mode")
            or ctx.get("module_install")
        )

    # ── Busca de duplicados ──────────────────────────────────────────

    @api.model
    def _gz_dominio_dup(self, cfg, ids_excluir=(), parent_id=False, company_id=False):
        dominio = []
        if ids_excluir:
            dominio.append(("id", "not in", list(ids_excluir)))
        if cfg["incluir_arquivados"]:
            dominio.append(("active", "in", (True, False)))
        if cfg["ignorar_filhos"] and parent_id:
            # Filiais/contatos do mesmo pai compartilham telefone e e-mail
            # legitimamente — não são duplicidade.
            dominio += ["!", "|", ("id", "=", parent_id), ("parent_id", "=", parent_id)]
        if cfg["por_empresa"] and company_id:
            dominio.append(("company_id", "in", (False, company_id)))
        return dominio

    @api.model
    def _gz_procurar_colisoes(self, valores, cfg, ids_excluir=(),
                              parent_id=False, company_id=False):
        """Dado {chave: valor_normalizado}, devolve [(chave, valor, parceiro)]."""
        base = self._gz_dominio_dup(cfg, ids_excluir, parent_id, company_id)
        achados = []
        Parceiro = self.env["res.partner"].with_context(active_test=not cfg["incluir_arquivados"])
        for chave, valor in valores.items():
            if not valor:
                continue
            # Domínios em notação prefixa fazem AND implícito por concatenação
            dominio = base + [(chave, "=", valor)]
            existente = Parceiro.sudo().search(dominio, limit=1)
            if existente:
                achados.append((chave, valor, existente))
        return achados

    @api.model
    def _gz_valores_normalizados(self, vals, chaves):
        """Extrai as chaves normalizadas a partir de um dicionário de vals."""
        saida = {}
        for chave in chaves:
            origem = ORIGEM[chave]
            if origem in vals:
                saida[chave] = NORMALIZADORES[chave](vals.get(origem))
        return saida

    @api.model
    def _gz_mensagem_duplicados(self, achados):
        """Monta o texto do aviso de contato duplicado.

        Nome específico, e não o genérico _gz_montar_mensagem que estava
        aqui: o gz_automation define um método HOMÔNIMO no MESMO modelo
        (res.partner) para montar mensagem de cobrança, com assinatura
        incompatível — (followup_line, faturas) contra (achados).

        Um sobrescrevia o outro no registry. Como o gz_automation carrega
        depois, o de cobrança vencia, e este aviso quebraria com
        TypeError ao ser acionado. Descoberto pelo registro de pontos de
        extensão, que sinalizou um "ponto" atravessando dois módulos
        onde não havia extensão nenhuma — só coincidência de nome.
        """
        linhas = []
        for chave, valor, parceiro in achados:
            linhas.append(
                _("• %(rotulo)s «%(valor)s» já consta no contato %(nome)s (ID %(id)s).",
                  rotulo=ROTULOS.get(chave, chave),
                  valor=valor,
                  nome=parceiro.display_name,
                  id=parceiro.id)
            )
        return "\n".join(linhas)

    # ── Aviso em tempo real (onchange) ───────────────────────────────

    @api.onchange("vat", "email", "phone", "name")
    def _onchange_gz_verificar_duplicidade(self):
        """Avisa enquanto o usuário digita, antes de salvar."""
        cfg = self._gz_dup_config()
        if not cfg["ativo"] or self._gz_dup_dispensado():
            return
        chaves = list(cfg["chaves"])
        if CHAVE_FRACA not in chaves:
            chaves.append(CHAVE_FRACA)  # nome sempre avisa, mesmo sem bloquear

        valores = {c: NORMALIZADORES[c](self[ORIGEM[c]]) for c in chaves}
        ids_excluir = [i for i in (self._origin.ids or []) if i]
        achados = self._gz_procurar_colisoes(
            valores, cfg, ids_excluir,
            parent_id=self.parent_id.id if self.parent_id else False,
            company_id=self.company_id.id if self.company_id else False,
        )
        if not achados:
            return
        return {
            "warning": {
                "title": _("Possível contato duplicado"),
                "message": _(
                    "%(lista)s\n\n"
                    "Verifique se não se trata do mesmo cadastro antes de continuar.",
                    lista=self._gz_mensagem_duplicados(achados),
                ),
            }
        }

    # ── Bloqueio no salvamento ───────────────────────────────────────

    def _gz_validar(self, valores, ids_excluir=(), parent_id=False, company_id=False):
        cfg = self._gz_dup_config()
        if not cfg["ativo"] or cfg["modo"] != "bloquear" or self._gz_dup_dispensado():
            return
        # Nome nunca bloqueia: homônimos são legítimos.
        valores = {c: v for c, v in valores.items() if c in CHAVES_FORTES}
        achados = self._gz_procurar_colisoes(
            valores, cfg, ids_excluir, parent_id, company_id)
        if achados:
            raise ValidationError(_(
                "Contato duplicado:\n\n%(lista)s\n\n"
                "Use valores diferentes ou edite o contato existente. "
                "Para permitir a duplicidade, mude o modo em "
                "Configurações → Contatos → Contatos duplicados.",
                lista=self._gz_mensagem_duplicados(achados),
            ))

    @api.model_create_multi
    def create(self, vals_list):
        cfg = self._gz_dup_config()
        if cfg["ativo"] and cfg["modo"] == "bloquear" and not self._gz_dup_dispensado():
            vistos = {}
            for vals in vals_list:
                valores = self._gz_valores_normalizados(vals, cfg["chaves"])
                # Duplicidade dentro do próprio lote (importação de planilha)
                for chave, valor in valores.items():
                    if valor and chave in CHAVES_FORTES:
                        if vistos.get((chave, valor)):
                            raise ValidationError(_(
                                "O arquivo/lote enviado repete %(rotulo)s «%(valor)s» "
                                "em mais de uma linha.",
                                rotulo=ROTULOS.get(chave, chave), valor=valor,
                            ))
                        vistos[(chave, valor)] = True
                self._gz_validar(
                    valores,
                    parent_id=vals.get("parent_id"),
                    company_id=vals.get("company_id"),
                )
        return super().create(vals_list)

    def write(self, vals):
        cfg = self._gz_dup_config()
        if cfg["ativo"] and cfg["modo"] == "bloquear" and not self._gz_dup_dispensado():
            valores = self._gz_valores_normalizados(vals, cfg["chaves"])
            if any(valores.values()):
                for parceiro in self:
                    parceiro._gz_validar(
                        valores,
                        ids_excluir=parceiro.ids,
                        parent_id=vals.get("parent_id", parceiro.parent_id.id),
                        company_id=vals.get("company_id", parceiro.company_id.id),
                    )
        return super().write(vals)

    # ── Auditoria da base existente ──────────────────────────────────

    def action_gz_listar_duplicados(self):
        """Lista os contatos que colidem em CPF/CNPJ, e-mail ou telefone.

        Serve para limpar a base já cadastrada — o bloqueio só impede
        duplicidades novas.
        
        SEM `@api.model` (08/09/2026): botão de view SEMPRE manda os
        ids selecionados como primeiro argumento posicional. Método
        comum passa por `call_kw_multi`, que consome os ids; um
        `@api.model` passa por `call_kw_model`, que os repassa — e o
        método não os espera:

            TypeError: ...() takes 1 positional argument but 2 were
            given

        Achado por verificador escrito depois de o mesmo defeito
        derrubar um botão novo em produção. Este aqui esperava o
        clique havia tempo — `self` pode vir vazio e o método não lê
        registro nenhum dele, então a remoção do decorador basta.
        """
        cfg = self._gz_dup_config()
        chaves = [c for c in cfg["chaves"] if c in CHAVES_FORTES] or list(CHAVES_FORTES)
        ids_suspeitos = set()
        for chave in chaves:
            grupos = self.env["res.partner"].with_context(active_test=False)._read_group(
                domain=[(chave, "!=", False)],
                groupby=[chave],
                aggregates=["id:count"],
                having=[("id:count", ">", 1)],
            )
            repetidos = [linha[0] for linha in grupos]
            if repetidos:
                ids_suspeitos.update(
                    self.env["res.partner"].with_context(active_test=False)
                    .search([(chave, "in", repetidos)]).ids)
        return {
            "type": "ir.actions.act_window",
            "name": _("Contatos duplicados"),
            "res_model": "res.partner",
            "view_mode": "list,form",
            "domain": [("id", "in", list(ids_suspeitos))],
            "context": {"create": False, "active_test": False},
            "help": _(
                "<p class='o_view_nocontent_smiling_face'>Nenhuma duplicidade "
                "encontrada</p><p>Não há contatos repetindo CPF/CNPJ, e-mail "
                "ou telefone.</p>"
            ),
        }
