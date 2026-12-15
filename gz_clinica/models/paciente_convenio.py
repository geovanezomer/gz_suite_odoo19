# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo import _, api, fields, models

from .familia_trava import registrar_saida_por_fora
from .gz_marcas import MARCA, gz_marca


class PacienteConvenio(models.Model):
    _name = "gz.clinica.paciente.convenio"
    _description = "Convênio do Paciente"
    _order = "ativo desc, id desc"

    paciente_id = fields.Many2one(
        "res.partner", required=True, ondelete="cascade",
        domain=[("is_paciente", "=", True)], help="Pessoa atendida pelo convênio.")
    # Agora aponta pra res.partner (empresas marcadas como convênio)
    convenio_id = fields.Many2one(
        "res.partner",
        string="Convênio",
        required=True,
        domain=[("is_convenio", "=", True), ("is_company", "=", True)], help="Convênio do vínculo. Define preços, regras e o plano comercial.")
    convenio_is_cooperativa = fields.Boolean(
        related="convenio_id.is_cooperativa",
        string="É Cooperativa",
        store=True,
    )
    numero_identificacao = fields.Char(
        "Número de Identificação",
        required=True,
        help="Número da Carteirinha (convênio) ou Número da UC (cooperativa).",
    )
    tipo_titularidade = fields.Selection(
        [("titular", "Titular"), ("dependente", "Dependente")],
        string="Titularidade",
        default="titular", help="Titular: quem autoriza a cobrança e responde pela família. Dependente: incluído pelo titular.")
    #: O TITULAR do vínculo, quando este paciente é dependente.
    #:
    #: **`Many2one`, e não `Char`** — trocado em 30/08/2026 depois de um
    #: cadastro que revelou a armadilha: com texto livre, dá para
    #: escrever o nome de alguém que NÃO EXISTE como paciente. E aí o
    #: dependente não pode ser atendido: não há registro para consulta,
    #: receita, prontuário nem cobrança.
    #:
    #: O nome do campo também induzia ao erro. "Nome do Titular" numa
    #: linha marcada como dependente é ambíguo: quem lê rápido preenche
    #: com o nome do DEPENDENTE, e o vínculo fica invertido.
    #:
    #: Com `Many2one` para `parent_id`, o cadastro errado deixa de ser
    #: possível: o titular tem que existir, e a relação de família já é
    #: a nativa do Odoo, que o portal usa para o titular ver a agenda
    #: dos dependentes.
    titular_id = fields.Many2one(
        "res.partner", string="Titular do vínculo",
        ondelete="restrict",
        domain="[('is_paciente', '=', True), ('id', '!=', paciente_id)]",
        help="Quem é o titular desta UC. Preencha apenas quando este "
             "paciente for dependente.\n\n"
             "O dependente precisa ter cadastro PRÓPRIO de paciente — "
             "sem ele não é possível marcar consulta, emitir receita "
             "nem cobrar procedimento em nome dele.")
    data_validade = fields.Date("Validade", help="Validade da carteirinha. Vencida, o check-in avisa (ou bloqueia, conforme a configuração).")
    ativo = fields.Boolean("Ativo", default=True, help="Desligar exclui a pessoa da família e fica no histórico. Religar dentro da quarentena é recusado.")
    #: Foto da carteirinha, frente e verso.
    #:
    #: O portal JÁ pedia isso: o aviso "sua carteirinha vence em breve"
    #: leva a uma tela onde não havia onde guardar a foto nova. Aviso
    #: que pede algo e não aceita é o mais frustrante que existe.
    carteirinha_frente = fields.Image(
        string="Carteirinha (frente)", max_width=1400, max_height=1400, help="Foto da frente da carteirinha, para conferência na recepção.")
    carteirinha_verso = fields.Image(
        string="Carteirinha (verso)", max_width=1400, max_height=1400, help="Foto do verso da carteirinha.")
    data_adesao = fields.Date(
        string="Associado desde",
        help="Aparece na carteirinha do portal.")
    observacoes = fields.Text("Observações", help="Anotações internas sobre o vínculo.")

    #: `titular_id` preenchido SE E SOMENTE SE a pessoa é dependente (T5,
    #: 12/10/2026). A família é lida pelo `titular_id`
    #: (`_gz_vinculos_familia`); com esta trava, "aponta um titular" e
    #: "é dependente" passam a ser a mesma coisa em qualquer leitura.
    #: Antes, titularidade VAZIA com titular passava pelo
    #: `_check_titularidade` e a pessoa entrava na mensalidade
    #: (`gz_familia_do_titular`) sem aparecer no portal
    #: (`_compute_gz_familia`). No banco, e não só no ORM: importação e
    #: script também gravam vínculo. O `create` confere antes (mensagem
    #: clara); esta é a garantia.
    _titular_so_de_dependente = models.Constraint(
        "CHECK ((titular_id IS NOT NULL) = "
        "(tipo_titularidade IS NOT DISTINCT FROM 'dependente'))",
        "O titular do vínculo só se preenche para DEPENDENTE, e todo "
        "dependente tem titular. Corrija a titularidade ou o titular.")

    # A FAMÍLIA MUDOU → o domínio das regras de acesso do portal também.
    #
    # A regra de notificação do portal lê `user.partner_id.
    # gz_dependente_ids`, e o Odoo guarda em cache o domínio avaliado
    # por usuário. Sem limpar, um dependente novo só apareceria para o
    # titular depois de um reinício. Vínculo muda raramente: o custo de
    # limpar é desprezível perto de um titular que "não vê" o filho.
    @api.model_create_multi
    def create(self, vals_list):
        self._gz_conferir_titularidade_vals(vals_list)
        # A filiação do dependente novo, também antes do INSERT (FF2, 19/10/2026;
        # `inclusao_dependentes.py`): aqui, no modelo, vale para a ficha, o RPC e a importação.
        self._gz_conferir_filiacao_vals(vals_list)
        registros = super().create(vals_list)
        self.env.registry.clear_cache()
        return registros

    @api.model
    def _gz_conferir_titularidade_vals(self, vals_list):
        """A trava de titularidade ANTES do INSERT.

        No `create` o Odoo grava primeiro e valida depois
        (`BaseModel._create` → `_validate_fields`): sem isto, quem cria
        um vínculo errado recebe o erro cru do banco (a constraint
        `_titular_so_de_dependente`), e não a mensagem que diz o que
        corrigir. Mesma regra de `_check_titularidade`."""
        padrao = None
        if any("tipo_titularidade" not in vals for vals in vals_list):
            padrao = self.default_get(["tipo_titularidade"]).get(
                "tipo_titularidade")
        Partner = self.env["res.partner"]
        for vals in vals_list:
            tipo = vals["tipo_titularidade"] if "tipo_titularidade" in vals \
                else padrao
            erro = self._gz_erro_titularidade(
                tipo, Partner.browse(vals.get("titular_id") or []),
                Partner.browse(vals.get("paciente_id") or []))
            if erro:
                raise ValidationError(erro)

    def write(self, vals):
        # A pessoa que PASSA a ser dependente ativa e nunca esteve no vínculo pede a filiação,
        # antes de gravar (FF2, 19/10/2026; FF3: também virar dependente e trocar a pessoa, e o
        # "aguardando aprovação" só pelo sistema — `inclusao_dependentes.py`).
        self._gz_conferir_filiacao_write(vals)
        titulares_saindo = self.browse()
        if vals.get("ativo") is False:
            titulares_saindo = self.filtered(
                lambda v: v.ativo and v.tipo_titularidade == "titular")
        # Q63 (obra 0512, correção 2; D2 da obra ARQ, fase 1 "registrar"): a saída de DEPENDENTE
        # sem a marca do servidor de um caminho de saída (termo, saída pelo próprio, mudar de
        # titular, transferência, cancelamento) fica registrada — RPC, MCP, ação de servidor. Ainda
        # não recusa (`familia_trava.py`). Aqui, na classe mais interna: vê o `vals` final.
        if "ativo" in vals and not vals["ativo"]:
            registrar_saida_por_fora(self.env, self.filtered(
                lambda v: v.ativo and v.tipo_titularidade == "dependente"))
        resultado = super().write(vals)
        if titulares_saindo:
            titulares_saindo._gz_desativar_dependentes()
        if {"ativo", "titular_id", "paciente_id",
                "tipo_titularidade"} & set(vals):
            self.env.registry.clear_cache()
        return resultado

    def _gz_desativar_dependentes(self):
        """O titular saiu do convênio → os dependentes dele saem junto.

        **O vazamento que fecha (22/09/2026).** A remessa da cooperativa
        acusa quem sumiu e desativa o vínculo do TITULAR — e só ele. Os
        dependentes continuavam "válidos" no check-in: consulta e
        procedimento para uma família que ninguém mais paga. A
        mensalidade é da UC; sem titular não há quem pague pelo resto.

        Só os dependentes DESTE titular NESTE convênio: a mesma pessoa
        pode ter vínculo próprio noutro convênio, que não é afetado.
        Registrado no cadastro de cada um — quem reativar precisa saber
        por que caiu.

        ODO-4 (obra 2011, onda 1): a trava da família (`_gz_travar_familia`,
        a mesma da inclusão e da aprovação) ANTES de ler quem está nela — a
        remessa e o "Ativo" desligado na lista também chegam aqui sem passar
        por `gz_cancelar_contrato`.
        """
        for titular in self:
            titular._gz_travar_familia(titular.paciente_id, titular.convenio_id)
            dependentes = self.sudo()._gz_vinculos_familia(
                titular.paciente_id, titular.convenio_id)
            if not dependentes:
                continue
            # S6 (obra ARQ F3): a multa de quem cai junto já está na soma do titular — a marca
            # do servidor diz à saída do dependente que não cobre de novo
            dependentes.with_context(gz_cascata_familia=MARCA).write({"ativo": False})
            for dep in dependentes:
                dep.paciente_id.with_context(
                    gz_registro_clinico=True).message_post(body=_(
                    "Vínculo com %(conv)s desativado junto com o do "
                    "titular %(tit)s."
                ) % {"conv": titular.convenio_id.display_name,
                     "tit": titular.paciente_id.display_name})

    def unlink(self):
        resultado = super().unlink()
        self.env.registry.clear_cache()
        return resultado

    @api.constrains("tipo_titularidade", "titular_id", "paciente_id")
    def _check_titularidade(self):
        """Titular preenchido SE E SOMENTE SE for dependente.

        As duas metades importam. Sem a primeira, um dependente fica
        órfão e a mensalidade da família não fecha. Sem a segunda,
        alguém marca titular (ou deixa a titularidade vazia) E preenche
        o titular dele, e uma leitura da família conta a pessoa enquanto
        a outra não (T5, 12/10/2026). No banco, a mesma regra é a
        constraint `_titular_so_de_dependente`.
        """
        for rec in self:
            erro = self._gz_erro_titularidade(
                rec.tipo_titularidade, rec.titular_id, rec.paciente_id)
            if erro:
                raise ValidationError(erro)

    @api.model
    def _gz_erro_titularidade(self, tipo, titular, paciente):
        """A mensagem do que está errado na titularidade, ou False.

        Uma regra só para o `create` (antes do INSERT) e para a
        constraint (depois do `write`)."""
        if tipo == "dependente" and not titular:
            texto = _(
                "Informe o titular do vínculo de %s. Sem ele, o "
                "dependente não entra na conta da família.")
        elif titular and tipo == "titular":
            texto = _(
                "%s está marcado como TITULAR e também aponta um "
                "titular. Escolha um dos dois.")
        elif titular and tipo != "dependente":
            texto = _(
                "%s aponta um titular, mas a titularidade não está "
                "marcada como DEPENDENTE. O titular do vínculo só se "
                "preenche para dependente.")
        elif titular and titular == paciente:
            texto = _("%s não pode ser titular de si mesmo.")
        else:
            return False
        return texto % (paciente.sudo().display_name or _("Este paciente"))

    @api.constrains("ativo", "paciente_id", "convenio_id", "titular_id",
                    "tipo_titularidade")
    def _check_familia_integra(self):
        """A família existe de verdade (26/09/2026).

        `_check_titularidade` valida a FORMA; esta valida a FAMÍLIA. Sem
        ela, dois caminhos que a tela não bloqueava:

        * a mesma pessoa ativa duas vezes no mesmo convênio (titular numa
          família e dependente em outra) — a mensalidade conta em dobro;
        * dependente ativo cujo titular não está ativo como TITULAR no
          mesmo convênio — o filho que continua depois que o pai saiu, ou
          que foi "trocado" para um convênio em que o pai nem está.

        Só vínculos ATIVOS: a cascata (titular sai, dependentes saem) e a
        readesão (titular volta, dependentes voltam depois) passam por
        estados em que isto não se aplica.

        P1 da onda 1: no meio da transferência de titularidade (marca do servidor
        `gz_transferencia_em_curso`, `vinculo_contrato.gz_transferir_titularidade`) a família
        passa por estados intermediários; a transferência chama esta conferência no fim."""
        if gz_marca(self.env, "gz_transferencia_em_curso"):
            return
        Vinc = self.sudo()
        for rec in self.filtered("ativo"):
            outro = Vinc.search([
                ("paciente_id", "=", rec.paciente_id.id),
                ("convenio_id", "=", rec.convenio_id.id),
                ("ativo", "=", True), ("id", "!=", rec.id)], limit=1)
            if outro:
                raise ValidationError(_(
                    "%(p)s já tem vínculo ativo com %(c)s (%(t)s). Uma "
                    "pessoa pertence a uma única família em cada convênio: "
                    "para mudar de família, desative o vínculo atual ou "
                    "use a transferência de titularidade.") % {
                    "p": rec.paciente_id.display_name,
                    "c": rec.convenio_id.display_name,
                    "t": dict(outro._fields["tipo_titularidade"].selection).get(
                        outro.tipo_titularidade, outro.tipo_titularidade)})
            if rec.tipo_titularidade == "dependente" and rec.titular_id:
                # O2C / D10 (dono 24/11; porte do C10-SRV6 do 20): UM TITULAR SÓ, em todos os
                # convênios — quem já é dependente ATIVO de um titular não entra (nem é religado)
                # como dependente de OUTRO titular; muda pelo "Mudar de titular". O mesmo titular
                # em dois convênios é a mesma família (vale). O legado (pessoas que já estavam em
                # duas famílias quando a regra entrou, `gz_titular_unico_legado`) não se barra entre
                # si: a lista "Dependente de mais de um titular" é a do gestor.
                outros = Vinc._gz_outro_titular(rec.paciente_id, rec.titular_id, excluir=rec,
                                                todos=True)
                if outros and not (rec.gz_titular_unico_legado
                                   and all(outros.mapped("gz_titular_unico_legado"))):
                    raise ValidationError(Vinc._gz_frase_outro_titular(outros[:1]))
                # ODO-4: a trava da família (a mesma do cancelamento) ANTES de ler o titular. Sem
                # ela, a aprovação lia o titular ainda ativo na fotografia dela enquanto o
                # cancelamento o desligava ao lado: as duas gravavam (linhas diferentes) e o
                # dependente ficava ativo sem titular. A trava grava a linha do titular: quem chega
                # depois do commit do outro é repetido pelo Odoo, já vendo o titular cancelado.
                rec._gz_travar_familia(rec.titular_id, rec.convenio_id)
                titular_ativo = Vinc.search_count([
                    ("paciente_id", "=", rec.titular_id.id),
                    ("convenio_id", "=", rec.convenio_id.id),
                    ("tipo_titularidade", "=", "titular"),
                    ("ativo", "=", True)])
                if not titular_ativo:
                    raise ValidationError(_(
                        "%(d)s é dependente de %(t)s, mas %(t)s não tem "
                        "vínculo ativo como TITULAR em %(c)s. O dependente "
                        "segue o titular: inclua (ou reative) primeiro o "
                        "titular, ou escolha outro titular.") % {
                        "d": rec.paciente_id.display_name,
                        "t": rec.titular_id.display_name,
                        "c": rec.convenio_id.display_name})

    # ------------------------------------------------------------------
    # O2C / D10: um titular só (porte do C10-SRV6 do Odoo 20)
    # ------------------------------------------------------------------
    @api.model
    def _gz_outro_titular(self, paciente, titular=None, excluir=None, todos=False):
        """O vínculo ATIVO em que `paciente` já é DEPENDENTE de um titular diferente de `titular`,
        em QUALQUER convênio (vazio = não há). "Uma pessoa não pode ser dependente de mais de 1
        titular": se já é dependente da mãe, não é do pai nem do marido — escolhe, e a recepção muda
        pelo "Mudar de titular" (`gz_mudar_titular`). Ser dependente do MESMO titular em dois
        convênios continua valendo (é a mesma família). `todos`: todos os achados, não só o 1º."""
        if not paciente:
            return self.sudo().browse()
        dominio = [("paciente_id", "=", paciente.id), ("ativo", "=", True),
                   ("tipo_titularidade", "=", "dependente")]
        if titular:
            dominio.append(("titular_id", "!=", titular.id))
        if excluir:
            dominio.append(("id", "not in", excluir.ids))
        return self.sudo().search(dominio, order="id", limit=None if todos else 1)

    @api.model
    def _gz_frase_outro_titular(self, vinculo, nome=None, para_associado=False):
        """A frase da recusa. Para a recepção diz ONDE a pessoa já está (o titular e o convênio);
        para o associado (site, portal), não — o titular de lá é dado de outra família."""
        registro = vinculo.sudo()
        nome = nome or registro.paciente_id.name or ""
        if para_associado:
            return _(
                "%s já é dependente de outro titular nesta clínica. Uma pessoa é dependente de um "
                "titular só: para mudar, a pessoa pede na recepção a troca de titular.",
                (nome.split() or [""])[0])
        return _(
            "%(p)s já é dependente de %(t)s (%(c)s). Uma pessoa é dependente de um titular só, em "
            "todos os convênios: para trocar, use \"Mudar de titular\" no vínculo de %(p)s.",
            p=nome, t=registro.titular_id.name or "", c=registro.convenio_id.name or "")

    @api.onchange("titular_id")
    def _onchange_titular_id(self):
        """Vincula a família e copia a UC.

        A UC é do TITULAR e a família herda — é assim que a cooperativa
        funciona. Copiar aqui evita o erro de digitar um número
        diferente para o dependente, que faria a remessa não bater.

        (Até 22/09/2026 também preenchia o `parent_id` — ver abaixo.)
        ver a agenda dos dependentes. Preenchê-lo aqui poupa uma
        segunda tela e impede que os dois fiquem em desacordo.
        """
        if not self.titular_id or not self.paciente_id:
            return
        # SEM `parent_id` (22/09/2026). O onchange punha o titular como
        # "pai" do dependente. No Odoo 19, contato com pai herda os
        # campos comerciais dele — e o CPF é um deles
        # (`_synced_commercial_fields`). O dependente recebia o CPF do
        # titular, a trava de CPF único recusava, e o vínculo falhava
        # com uma mensagem que apontava a causa errada. No sentido
        # inverso, editar CPF ou endereço do dependente alteraria o do
        # titular. A família agora é ESTE registro: `titular_id`, lido
        # por `res.partner.gz_dependente_ids` / `gz_titular_familia_id`.
        vinculo_titular = self.search([
            ("paciente_id", "=", self.titular_id.id),
            ("convenio_id", "=", self.convenio_id.id),
            ("tipo_titularidade", "=", "titular"),
        ], limit=1)
        if vinculo_titular and not self.numero_identificacao:
            self.numero_identificacao = vinculo_titular.numero_identificacao

    @api.onchange("tipo_titularidade")
    def _onchange_tipo_titularidade(self):
        """Deixou de ser dependente → o titular sai (T5, 12/10/2026).

        Na ficha do paciente o campo "Titular do vínculo" some quando a
        titularidade é TITULAR (`paciente_views.xml`), mas o valor
        ficava: quem marcava dependente, escolhia o titular e voltava
        atrás salvava um erro sobre um campo que não estava na tela."""
        if self.tipo_titularidade != "dependente" and self.titular_id:
            self.titular_id = False

    # ------------------------------------------------------------------
    # Família: UMA primitiva, e o resto são camadas finas sobre ela
    # ------------------------------------------------------------------
    @api.model
    def _gz_vinculos_familia(self, titulares, convenio=None,
                             incluir_pendentes=False):
        """Os vínculos dos DEPENDENTES destes titulares — a família.

        **Critério único (T5, 12/10/2026):** vínculo ATIVO com
        `titular_id = X` e `paciente_id ≠ X`. Antes havia dois: o portal
        (`_compute_gz_familia`) exigia titularidade "dependente", a
        mensalidade (`gz_familia_do_titular`) não exigia, e o mesmo
        vínculo entrava numa conta e ficava fora da outra. A constraint
        `_titular_so_de_dependente` garante que "aponta um titular" é
        "é dependente"; o filtro `paciente_id ≠ X` protege do vínculo
        legado "titular de si mesmo".

        `titulares`: `res.partner` (vários de uma vez, para os computes).
        `convenio`: limita aos convênios dados; vazio = todos.
        `incluir_pendentes`: soma quem o autoatendimento incluiu e
        AGUARDA APROVAÇÃO (inativo, `aguardando_aprovacao`) — a família
        que a tela mostra e o limite do plano contam; portal, fatura e
        mensalidade, não.

        Busca com `sudo()` (a família é lida dentro da regra de acesso do
        portal) e devolve no ambiente de quem chamou, na ordem do modelo.
        """
        ids = [i for i in titulares.ids if isinstance(i, int)]
        if not ids:
            return self.browse()
        dominio = [("titular_id", "in", ids)]
        if convenio:
            dominio.append(("convenio_id", "in", convenio.ids))
        if incluir_pendentes:
            dominio += ["|", ("ativo", "=", True),
                        ("aguardando_aprovacao", "=", True)]
        else:
            dominio.append(("ativo", "=", True))
        vinculos = self.sudo().search(dominio).filtered(
            lambda v: v.paciente_id != v.titular_id)
        return self.browse(vinculos.ids)

    @api.private
    @api.model
    def gz_familia_do_titular(self, paciente, convenio=None):
        """Os vínculos da família nesta UC: o titular e os dependentes.

        **Fonte única de "quem está na minha UC".** O portal, a
        cobrança e a competência precisam da mesma resposta — três
        contagens diferentes fariam a mensalidade divergir entre a tela
        e a fatura.

        Parte do vínculo do próprio paciente, não do `child_ids`: quem
        define a família aqui é a UC, e um filho cadastrado no
        `res.partner` sem vínculo de convênio não paga mensalidade.
        Foi exatamente essa confusão que fez o portal mostrar R$ 36
        quando havia dois na UC.

        Funciona nos dois sentidos — chamado pelo titular devolve ele e
        os dependentes; chamado por um dependente devolve a mesma
        família. Sem isso, o dependente que acessa o portal veria uma
        conta diferente da do titular.

        Camada fina (T5, 12/10/2026): o vínculo ATIVO do titular nesta
        UC mais os dependentes de `_gz_vinculos_familia` — a mesma
        família que o portal vê em `gz_dependente_ids`.
        """
        Vinculo = self.sudo()
        meu = Vinculo.search([
            ("paciente_id", "=", paciente.id),
            ("ativo", "=", True),
        ] + ([("convenio_id", "=", convenio.id)] if convenio else []),
            limit=1)
        if not meu:
            return self.browse()

        titular = meu.titular_id or meu.paciente_id
        do_titular = meu if not meu.titular_id else Vinculo.search([
            ("paciente_id", "=", titular.id),
            ("convenio_id", "=", meu.convenio_id.id),
            ("ativo", "=", True)], limit=1)
        familia = do_titular | Vinculo._gz_vinculos_familia(
            titular, meu.convenio_id)
        return familia.sorted()

    @api.private
    @api.model
    def gz_mensalidade_da_familia(self, paciente, convenio=None):
        """Quanto a família paga por mês nesta UC.

        Devolve dicionário e não número: a tela precisa mostrar QUEM
        paga o quê, e um total sozinho não responde "por que R$ 72?".
        """
        vinculos = self.gz_familia_do_titular(paciente, convenio)
        if not vinculos:
            return {"total": 0.0, "pessoas": [], "convenio": False}

        conv = vinculos[0].convenio_id
        pessoas = []
        for v in vinculos.sorted(
                key=lambda r: (r.tipo_titularidade != "titular",
                               r.paciente_id.name or "")):
            valor = (conv.valor_mensalidade if v.tipo_titularidade == "titular"
                     else conv.valor_dependente) or 0.0
            pessoas.append({
                "vinculo_id": v.id,
                "paciente_id": v.paciente_id.id,
                "nome": v.paciente_id.name,
                "titularidade": v.tipo_titularidade,
                "valor": valor,
                "uc": v.numero_identificacao or "",
                "validade": v.data_validade,
                "situacao": v.gz_situacao if "gz_situacao" in v._fields else "",
            })
        return {
            "convenio": conv,
            "pessoas": pessoas,
            "total": sum(p["valor"] for p in pessoas),
        }


class ResPartnerFamilia(models.Model):
    """A família vista do parceiro — derivada do registro do convênio.

    **Fonte única** para portal, fatura, agenda, notificações, voucher e
    regra de acesso. Substitui `parent_id`/`child_ids`, que para pessoa
    física arrastam o CPF e o endereço entre titular e dependente (ver
    `_onchange_titular_id`).

    O registro do convênio é genérico de propósito: na cooperativa o
    número é a UC; noutro convênio será a carteirinha. Quem é da família
    é quem tem vínculo ATIVO apontando para o titular — o mesmo critério
    de `gz_familia_do_titular`, que decide a mensalidade.

    Não armazenado e calculado com `sudo()`: é lido dentro da regra de
    acesso do portal, avaliada com o usuário do portal, que não enxerga
    os vínculos diretamente.
    """

    _inherit = "res.partner"

    gz_dependente_ids = fields.Many2many(
        "res.partner", string="Dependentes",
        relation="gz_familia_dependente_rel",
        column1="titular_id", column2="dependente_id",
        compute="_compute_gz_familia",
        help="Pacientes com vínculo de convênio ATIVO que aponta esta "
             "pessoa como titular.")
    gz_titular_familia_id = fields.Many2one(
        "res.partner", string="Titular da família",
        compute="_compute_gz_familia",
        help="Titular do vínculo ativo em que esta pessoa é dependente.")

    def _compute_gz_familia(self):
        """Camada fina sobre `_gz_vinculos_familia` (T5, 12/10/2026).

        Até aqui exigia titularidade "dependente", e a mensalidade não:
        o mesmo vínculo entrava numa conta e ficava fora da outra. Agora
        os dois lados saem da primitiva, numa chamada para o conjunto:
        os titulares são estas pessoas MAIS os titulares de quem, entre
        elas, aponta um titular."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        ids = [i for i in self.ids if isinstance(i, int)]
        dependentes, titular = {}, {}
        if ids:
            titulares = self.browse(ids) | Vinculo.search([
                ("paciente_id", "in", ids), ("ativo", "=", True),
                ("titular_id", "!=", False)]).titular_id
            for v in Vinculo._gz_vinculos_familia(titulares):
                dependentes.setdefault(v.titular_id.id, set()).add(
                    v.paciente_id.id)
                if v.paciente_id.id in ids:
                    titular.setdefault(v.paciente_id.id, v.titular_id.id)
        for parceiro in self:
            parceiro.gz_dependente_ids = [
                (6, 0, sorted(dependentes.get(parceiro.id, ())))]
            parceiro.gz_titular_familia_id = titular.get(parceiro.id, False)

    def gz_familia_ids(self):
        """Ids da família inteira desta pessoa: titular + dependentes.

        Chamado por um dependente, devolve a MESMA família que o titular
        vê — a mesma regra de `gz_familia_do_titular`. Camada fina sobre
        `_compute_gz_familia`, que lê a primitiva `_gz_vinculos_familia`.
        """
        self.ensure_one()
        titular = self.gz_titular_familia_id or self
        return [titular.id] + titular.gz_dependente_ids.ids
