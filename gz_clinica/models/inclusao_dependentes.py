# -*- coding: utf-8 -*-
"""Inclusão de dependentes — UM caminho, para o portal e o autoatendimento.

Morava dentro do controlador do portal. O autoatendimento (landing page)
passou a precisar da mesma coisa, e duas cópias da regra envelheceriam
separadas (27/09/2026).

Todos os dependentes numa gravação SÓ: é o que faz a família receber UM
termo de inclusão (gz_contratos_clinica agrupa os vínculos criados
juntos). As regras do plano (trocas, quarentena, máximo de dependentes)
valem aqui, porque valem na criação do vínculo.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PacienteConvenioInclusao(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    aguardando_aprovacao = fields.Boolean(
        "Aguardando aprovação", readonly=True, copy=False, index=True,
        help="Incluído pelo autoatendimento: fica INATIVO até alguém da equipe "
             "conferir e aprovar. O OK final é sempre humano (28/09/2026).")

    # ── Filiação: o dependente NOVO entra com os dois nomes (FF2, 19/10/2026) ────────
    #
    # F1-B1 da auditoria funcional da 1910b: a trava da f1 lia o comando da aba Convênio da ficha
    # (linha nova e ativa) — a linha criada DESLIGADA e religada depois, e o vínculo gravado direto
    # no modelo (RPC, importação), entravam ATIVOS sem os nomes. A regra passa para o vínculo, no
    # `create` e no `write` (chamadas no `paciente_convenio.py`, ANTES do INSERT e antes das regras
    # do plano e do termo, como `_gz_conferir_titularidade_vals`): o vínculo de DEPENDENTE que fica
    # ATIVO pela PRIMEIRA vez exige os dois nomes no cadastro (`res.partner._gz_exigir_filiacao`).
    #
    # "Pela primeira vez" = sem histórico de família neste vínculo (`gz.clinica.vinculo.evento`,
    # imutável): a inclusão (`_gz_incluir_dependente`, `vinculo_contrato.py`) ou a saída de quem
    # estava ativo (`exclusao` — cobre o vínculo anterior ao histórico, que ganha a saída ao ser
    # desligado). Ficam livres: religar quem já esteve na família, mudar de família e a
    # transferência (o vínculo já está ativo: nada "fica ativo"), e a APROVAÇÃO do autoatendimento
    # (`aguardando_aprovacao`: o site já validou a linha; o pedido de antes da 1910b, já assinado,
    # continua aprovável sem os nomes — "os já assinados ficam como estão").
    #
    # Vale para a gravação feita por PESSOA (tela, RPC, importação, MCP — que grava `with_user`).
    # O código do sistema em `sudo` (a primitiva `_gz_incluir_dependentes` e os fluxos que já
    # conferiram antes: aprovação, família que recomeça) não é barrado aqui: é ele quem valida o
    # dado de quem chama (o site, `_gz_validar`), e o portal do `gz_clinica` sozinho inclui só com o
    # nome (decisão 4 da f1). `env.su` não vem do cliente, ao contrário do contexto.
    #
    # FF3 (19/10/2026, confirmação de segurança da f2):
    # * F2-B1 — "Aguardando aprovação" é do SISTEMA: só o autoatendimento marca (em `sudo`, aqui em
    #   `_gz_incluir_dependentes` e no `gz_clinica_adesao`), e a aprovação de verdade liga em `sudo`.
    #   Fora do `sudo`, marcar é recusado (no `create` — também pelo padrão do contexto ou do
    #   `ir.default` do usuário — e no `write`), e o "aguardando" deixou de livrar quem liga: a
    #   recepção marcava e ligava em duas gravações, e o dependente entrava sem os nomes.
    # * F2-B2 — a regra olha a PESSOA que passa a ser dependente ativa no vínculo, e não só o
    #   "ligar": também o vínculo ATIVO que vira dependente (o titular de antes do histórico, pela
    #   coluna "Titularidade" da ficha) e o que troca de pessoa (vale para a pessoa NOVA). E "já
    #   esteve na família" é a inclusão ou a saída DESTA pessoa NESTE vínculo: o histórico de quem
    #   estava antes no vínculo não serve a quem entra.
    #
    # FL1 (20/10/2026, pacote 2010c — pedido do dono): os dois nomes passam a ser OPCIONAIS, salvo
    # na unidade que liga "Nome dos pais obrigatório" (`res.company.gz_filiacao_obrigatoria`, padrão
    # desligado). A unidade que decide é a do VÍNCULO: a "Filial que atende" do convênio (a regra
    # dos termos, `gz_contratos_clinica` `_gz_sign_empresa`), sem ela a do paciente, sem ela a
    # empresa ativa de quem grava (`_gz_empresa_da_filiacao`). Desligada, a trava não pede nada; o
    # "aguardando aprovação" continua só do sistema (F2-B1 não depende da chave), e o texto
    # preenchido passa pelas mesmas regras (`res.partner._gz_filiacao_normalizar`, sempre).
    _GZ_EVENTOS_JA_NA_FAMILIA = ("inclusao", "exclusao")

    @api.model
    def _gz_empresa_da_filiacao(self, convenio, paciente):
        """A unidade cuja chave "Nome dos pais obrigatório" vale para este vínculo: a "Filial que
        atende" do convênio; sem ela (convênio de todas as unidades), a empresa do paciente; sem
        ela, a empresa ativa de quem grava."""
        return (convenio.sudo().convenio_company_id or paciente.sudo().company_id
                or self.env.company)

    @api.model
    def _gz_filiacao_exigida(self, convenio, paciente):
        """A unidade do vínculo exige os dois nomes do dependente novo? (FL1)"""
        return bool(self._gz_empresa_da_filiacao(convenio, paciente).sudo().gz_filiacao_obrigatoria)

    def _gz_recusar_aguardando(self):
        raise ValidationError(_(
            "\"Aguardando aprovação\" é marcado só pelo autoatendimento, quando a família envia o "
            "pedido pelo site — e quem aprova é a conferência do pedido. Para incluir o dependente "
            "pela recepção, ligue \"Ativo\" no convênio do paciente."))

    @api.model
    def _gz_conferir_filiacao_vals(self, vals_list):
        """`create` fora do `sudo`: o vínculo de dependente que NASCE ativo é sempre uma inclusão
        nova (pede os dois nomes); e ninguém nasce "aguardando aprovação" pela mão de uma pessoa.
        Os campos ausentes vêm do padrão (`default_get`: contexto, `ir.default`), como no
        `create`."""
        if self.env.su:
            return
        faltando = [campo for campo in ("ativo", "tipo_titularidade", "aguardando_aprovacao")
                    if any(campo not in vals for vals in vals_list)]
        padrao = self.default_get(faltando) if faltando else {}
        Partner = self.env["res.partner"]
        for vals in vals_list:
            def valor(campo, vals=vals):
                return vals[campo] if campo in vals else padrao.get(campo)
            if valor("aguardando_aprovacao"):
                self._gz_recusar_aguardando()
            if valor("ativo") and valor("tipo_titularidade") == "dependente" \
                    and vals.get("paciente_id"):
                pessoa = Partner.browse(vals["paciente_id"])
                if self._gz_filiacao_exigida(Partner.browse(vals.get("convenio_id") or []),
                                             pessoa):
                    pessoa._gz_exigir_filiacao()

    def _gz_conferir_filiacao_write(self, vals):
        """`write` fora do `sudo` — e a aprovação da solicitação "convênio" do portal, no ambiente
        de quem aprova (`portal_autonomia.py`, F2-B3): a pessoa que PASSA a ser dependente ativa
        neste vínculo (ligar, virar dependente estando ativo, trocar a pessoa de um dependente
        ativo) e nunca esteve nele (sem inclusão nem saída DELA aqui) precisa dos dois nomes.
        Livres: quem já era dependente ativo da mesma pessoa (mudar de família, corrigir a UC) e
        religar quem já esteve no vínculo. Marcar "aguardando aprovação" é recusado (F2-B1)."""
        if self.env.su:
            return
        if vals.get("aguardando_aprovacao"):
            self._gz_recusar_aguardando()
        if not {"ativo", "tipo_titularidade", "paciente_id"} & set(vals):
            return
        entrando = []
        Partner = self.env["res.partner"]
        for vinculo in self.sudo():
            pessoa = vals["paciente_id"] if "paciente_id" in vals else vinculo.paciente_id.id
            ativo = vals["ativo"] if "ativo" in vals else vinculo.ativo
            tipo = vals["tipo_titularidade"] if "tipo_titularidade" in vals \
                else vinculo.tipo_titularidade
            if not (ativo and tipo == "dependente" and pessoa):
                continue
            if vinculo.ativo and vinculo.tipo_titularidade == "dependente" \
                    and vinculo.paciente_id.id == pessoa:
                continue                  # já é dependente ativo desta pessoa: ninguém entra
            convenio = Partner.browse(vals["convenio_id"]) if "convenio_id" in vals \
                else vinculo.convenio_id
            if not self._gz_filiacao_exigida(convenio, Partner.browse(pessoa)):
                continue                  # a unidade do vínculo não exige os nomes (FL1)
            entrando.append((vinculo.id, pessoa))
        if not entrando:
            return
        ja_na_familia = {(vinculo.id, paciente.id) for vinculo, paciente in
                         self.env["gz.clinica.vinculo.evento"].sudo()._read_group(
                             [("vinculo_id", "in", [v for v, _p in entrando]),
                              ("paciente_id", "in", [p for _v, p in entrando]),
                              ("tipo", "in", self._GZ_EVENTOS_JA_NA_FAMILIA)],
                             ["vinculo_id", "paciente_id"])}
        for chave in entrando:
            if chave not in ja_na_familia:
                Partner.browse(chave[1])._gz_exigir_filiacao()

    @api.model
    def _gz_incluir_dependentes(self, titular_vinculo, pessoas, origem="portal", ativo=True):
        """Cria os dependentes e os vínculos na família do titular.

        `pessoas`: lista de dicts com nome e, opcionais, cpf, data_nascimento,
        sexo, telefone, email, foto (base64), nome_mae e nome_pai (a filiação
        vai para o cadastro com os outros dados, antes do termo — 19/10/2026;
        quem chama decide se é obrigatória). Sem `parent_id`: no Odoo 19 ele
        copiava o CPF do titular para o dependente, e a trava de CPF único
        recusava. Levanta UserError/ValidationError se uma regra recusar —
        quem chama decide o que fazer (o portal mostra o erro).

        `ativo=False`: os dependentes nascem AGUARDANDO APROVAÇÃO — inativos,
        sem as regras do plano e sem termo automático (as duas coisas só
        valem para vínculo ativo). As regras são conferidas quando a equipe
        aprova, ao ativar."""
        titular_vinculo = titular_vinculo.sudo()
        Partner = self.env["res.partner"].sudo()
        dependentes = Partner.browse()
        for pessoa in pessoas:
            vals = {
                "name": pessoa["nome"].strip(),
                "is_company": False,
                "is_paciente": True,
                "phone": pessoa.get("telefone") or False,
                "email": pessoa.get("email") or False,
            }
            for campo, chave in (("vat", "cpf"), ("data_nascimento", "data_nascimento"),
                                 ("sexo", "sexo"), ("image_1920", "foto"),
                                 ("gz_nome_mae", "nome_mae"), ("gz_nome_pai", "nome_pai")):
                if pessoa.get(chave):
                    vals[campo] = pessoa[chave]
            dependentes |= Partner.create(vals)
        vals_vinculos = []
        for dependente in dependentes:
            vals = {
                "paciente_id": dependente.id,
                "convenio_id": titular_vinculo.convenio_id.id,
                "tipo_titularidade": "dependente",
                "titular_id": titular_vinculo.paciente_id.id,
                "numero_identificacao": titular_vinculo.numero_identificacao,
            }
            if not ativo:
                vals.update(ativo=False, aguardando_aprovacao=True)
            if "uc_id" in self._fields and titular_vinculo.uc_id:
                vals["uc_id"] = titular_vinculo.uc_id.id
            vals_vinculos.append(vals)
        vinculos = self.sudo().create(vals_vinculos)   # UMA gravação → UM termo
        Indicacao = self.env["gz.clinica.indicacao"].sudo()
        for dependente in dependentes:
            Indicacao.create({
                "indicador_id": titular_vinculo.paciente_id.id,
                "indicado_id": dependente.id,
                "tipo": "dependente",
                "origem": origem,
                "estado": "registrada",
            })
        return vinculos


class ResPartnerFamilia(models.Model):
    """A família do titular à vista (28/09/2026): o sistema já calculava os
    dependentes (`gz_dependente_ids`), mas nenhuma tela os mostrava."""
    _inherit = "res.partner"

    gz_familia_count = fields.Integer("Família", compute="_compute_gz_familia_count")

    def _compute_gz_familia_count(self):
        """Os dependentes ativos e os que AGUARDAM APROVAÇÃO — pela
        primitiva da família (`_gz_vinculos_familia`, T5 12/10/2026)."""
        dados = {}
        for v in self.env["gz.clinica.paciente.convenio"].sudo()._gz_vinculos_familia(
                self, incluir_pendentes=True):
            dados[v.titular_id.id] = dados.get(v.titular_id.id, 0) + 1
        for rec in self:
            rec.gz_familia_count = dados.get(rec.id, 0)

    def action_gz_ver_familia(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": _("Família de %s") % self.name,
            "res_model": "gz.clinica.paciente.convenio", "view_mode": "list",
            "views": [(self.env.ref("gz_clinica.view_gz_familia_list").id, "list")],
            "search_view_id": self.env.ref("gz_clinica.view_gz_familia_search").id,
            # O critério da família (`_gz_vinculos_familia`) em domínio.
            "domain": [("titular_id", "=", self.id), ("paciente_id", "!=", self.id)],
            "context": {"search_default_f_familia": 1, "active_test": False, "create": False},
        }
