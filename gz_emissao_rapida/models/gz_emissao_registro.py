# -*- coding: utf-8 -*-
"""
Registro de cada emissão feita pela tela pública.

Existe por duas razões: rastreabilidade — saber quem emitiu o quê — e
resiliência. A administração tributária pode demorar ou rejeitar, e o
cliente já foi embora. O registro guarda o que aconteceu para que a nota
possa ser reenviada depois sem refazer o atendimento.
"""
import logging
from datetime import timedelta

from psycopg2 import errors as pg_errors

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gz_documento import gz_documento_valido
from .gz_valor_extenso import numero_br, reais, valor_por_extenso

_logger = logging.getLogger(__name__)


class GzEmissaoRegistro(models.Model):
    _name = "gz.emissao.registro"
    _description = "Emissão Rápida"
    _order = "create_date desc"
    _rec_name = "display_name"

    link_id = fields.Many2one("gz.emissao.link", string="Operador",
                              required=True, readonly=True, ondelete="restrict")
    company_id = fields.Many2one("res.company", string="Empresa",
                                 required=True, readonly=True)
    partner_id = fields.Many2one("res.partner", string="Tomador",
                                 readonly=True)
    move_id = fields.Many2one("account.move", string="Fatura", readonly=True,
                              ondelete="set null")

    descricao = fields.Text(string="Serviço prestado", readonly=True)
    valor = fields.Monetary(string="Valor", readonly=True,
                            currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", readonly=True,
                                  default=lambda s: s.env.company.currency_id)
    forma_pagamento = fields.Selection([
        ("dinheiro", "Dinheiro"),
        ("cartao", "Cartão"),
        ("pix", "PIX"),
    ], string="Forma de pagamento", readonly=True)

    pagamento_ids = fields.One2many(
        "gz.emissao.pagamento", "registro_id", string="Formas de pagamento",
        readonly=True,
        help="Uma linha por forma. Pagamento dividido gera um lançamento "
             "por forma, cada um no diário dela — é o que faz o dinheiro "
             "cair no caixa e o cartão ficar em recebimentos pendentes "
             "sem regra especial no código.")

    formas_resumo = fields.Char(
        string="Pagamento", compute="_compute_formas_resumo",
        help="Como o atendimento foi pago, por extenso. Sai no recibo.")

    @api.depends("pagamento_ids.forma", "pagamento_ids.valor",
                 "forma_pagamento", "valor")
    def _compute_formas_resumo(self):
        rotulos = dict(self._fields["forma_pagamento"].selection)
        for rec in self:
            if len(rec.pagamento_ids) > 1:
                rec.formas_resumo = " + ".join(
                    "%s %s" % (rotulos.get(l.forma, l.forma), reais(l.valor))
                    for l in rec.pagamento_ids)
            else:
                rec.formas_resumo = rotulos.get(rec.forma_pagamento, "")

    tipo = fields.Selection([
        ("nota", "Nota Fiscal"),
        ("recibo", "Recibo simples"),
    ], string="Documento", default="nota", readonly=True,
        help="Recibo simples não dispara NFS-e. O lançamento financeiro "
             "acontece igual — o dinheiro entra na contabilidade —, apenas "
             "o documento fiscal não é emitido.")
    numero_recibo = fields.Char(string="Nº do recibo", readonly=True, copy=False)
    motivo_recibo = fields.Char(
        string="Motivo", readonly=True,
        help="Por que não houve emissão de nota. Campo livre, para que a "
             "decisão fique registrada.")

    #: FIN-6 / UIX-02 (avaliação de 11/11/2026): a chave que o formulário gera a cada envio. O
    #: segundo POST com a mesma chave (duplo toque, F5 no resultado) devolve ESTE atendimento.
    chave_envio = fields.Char("Chave do envio", readonly=True, copy=False)
    #: ENG-04 / FIN-11: quantas vezes a rotina tentou a nota de novo (para no `TETO_TENTATIVAS`).
    tentativas = fields.Integer("Tentativas automáticas", readonly=True, copy=False, default=0,
                                help="Quantas vezes a retentativa automática tentou emitir esta "
                                     "nota. No teto, ela para: corrija o motivo e use Reemitir.")

    _chave_envio_unica = models.UniqueIndex(
        "(link_id, chave_envio) WHERE chave_envio IS NOT NULL",
        "Este envio já foi recebido.")

    #: ENG-04: teto da retentativa automática. Erro permanente (CPF inválido, serviço sem código)
    #: não se resolve tentando: depois disso, alguém olha.
    TETO_TENTATIVAS = 5

    situacao = fields.Selection([
        ("recebido", "Pago, nota pendente"),
        ("emitida", "Nota emitida"),
        ("recibo", "Recibo emitido"),
        ("erro", "Erro na emissão"),
        ("cancelado", "Cancelado"),
    ], string="Situação", default="recebido", readonly=True)
    mensagem_erro = fields.Text(string="Mensagem", readonly=True)

    enviar_email = fields.Boolean(string="Enviar por e-mail", readonly=True)
    enviar_whatsapp = fields.Boolean(string="Enviar por WhatsApp", readonly=True)
    telefone = fields.Char(string="Telefone", readonly=True)

    # ==================================================================
    # Campos derivados que o recibo usa
    #
    # Ficam no modelo, e não no template, porque o mesmo texto sai em
    # três lugares: a tela do balcão, o PDF e o backoffice. Calculado no
    # QWeb, divergiria entre eles na primeira alteração.
    # ==================================================================
    valor_extenso = fields.Char(
        string="Valor por extenso", compute="_compute_valor_extenso",
        help="Escrito por extenso porque é o que dá ao recibo a função "
             "de prova: algarismo se adultera, extenso não.")
    data_local = fields.Char(
        string="Data e hora", compute="_compute_data_local",
        help="A data do atendimento no fuso da empresa. O create_date é "
             "gravado em UTC.")
    numero_documento = fields.Char(
        string="Nº do documento", compute="_compute_numero_documento")

    @api.depends("valor")
    def _compute_valor_extenso(self):
        for rec in self:
            rec.valor_extenso = valor_por_extenso(rec.valor)

    @api.depends("create_date", "company_id")
    def _compute_data_local(self):
        """Converte o create_date para o fuso da empresa.

        Isto corrige um defeito visível: o recibo impresso às 14h53 saía
        com 17h22 no corpo. O ``create_date`` é gravado em UTC, e a tela
        pública o formatava direto — sem usuário logado, não havia fuso
        de sessão para o Odoo aplicar sozinho.

        Três horas de diferença num comprovante de pagamento não é
        detalhe estético: é a hora que o cliente vai conferir contra o
        extrato do cartão.
        """
        for rec in self:
            if not rec.create_date:
                rec.data_local = ""
                continue
            rec.data_local = rec._gz_para_fuso(rec.create_date).strftime(
                "%d/%m/%Y às %H:%M")

    def _gz_para_fuso(self, momento):
        """Datetime UTC convertido para o fuso da EMPRESA.

        Da empresa, e não do usuário que imprime. O horário num
        comprovante é o do atendimento — o mesmo papel precisa mostrar a
        mesma hora quando sai pela tela do balcão e quando o financeiro
        tira a segunda via de outro fuso.

        Mesmo padrão do painel de chamada do gz_clinica, que também é
        rota pública e também não tem usuário para consultar.
        """
        self.ensure_one()
        nome = (self.company_id.sudo().partner_id.tz
                or "America/Sao_Paulo")
        try:
            fuso = pytz.timezone(nome)
        except pytz.UnknownTimeZoneError:
            fuso = pytz.timezone("America/Sao_Paulo")
        return pytz.utc.localize(momento).astimezone(fuso)

    def _gz_hoje(self):
        """A data de HOJE no fuso da empresa — a mesma régua da hora que o
        comprovante mostra. `context_today` usa o fuso do USUÁRIO: com o
        técnico em Europe/Brussels, depois das 19h de Brasília a fatura
        saía com a data de amanhã (26/09/2026)."""
        return self._gz_para_fuso(fields.Datetime.now()).date()

    @api.depends("numero_recibo", "move_id.name")
    def _compute_numero_documento(self):
        """Identificação do comprovante.

        Recibo tem série própria (RC/AAAA/NNNN). Comprovante de operação
        com nota fiscal usa o número da fatura — criar uma segunda série
        para ele sugeriria que o comprovante substitui a NFS-e, e não
        substitui.
        """
        for rec in self:
            rec.numero_documento = (
                rec.numero_recibo
                or (rec.move_id.name if rec.move_id else "")
                or "—")

    def gz_recibo_dados(self):
        """Dicionário único que alimenta o recibo em PDF e em tela.

        Existe para que as duas saídas não divirjam. Um recibo que sai
        diferente conforme o botão apertado é problema de auditoria, não
        de layout.
        """
        self.ensure_one()
        company = self.company_id
        momento = (self._gz_para_fuso(self.create_date)
                   if self.create_date else False)
        meses = ("janeiro", "fevereiro", "março", "abril", "maio", "junho",
                 "julho", "agosto", "setembro", "outubro", "novembro",
                 "dezembro")
        if momento:
            data_extenso = "%d de %s de %d" % (
                momento.day, meses[momento.month - 1], momento.year)
        else:
            data_extenso = ""

        # Milhar com ponto e decimal com vírgula. O QWeb tem widget de
        # moeda, mas ele depende do idioma configurado no banco — e este
        # documento sai por rota pública, sem usuário logado, onde o
        # idioma resolvido é o do sistema. Formatar aqui é previsível.
        valor_formatado = numero_br(self.valor)

        return {
            "registro": self,
            "company": company,
            "valor_formatado": valor_formatado,
            "eh_recibo": self.tipo == "recibo",
            "titulo": ("RECIBO" if self.tipo == "recibo"
                       else "COMPROVANTE DE PAGAMENTO"),
            "data_extenso": data_extenso,
            "local": company.city or "",
            "uf": company.state_id.code or "",
            # formas_resumo, e não o rótulo da forma única: num
            # pagamento dividido o recibo precisa dizer quanto foi em
            # cada forma, senão o cliente confere o extrato do cartão
            # contra um papel que diz "Dinheiro".
            "forma_rotulo": self.formas_resumo or dict(
                self._fields["forma_pagamento"].selection,
            ).get(self.forma_pagamento, ""),
            "numero_nfse": (self.move_id.l10n_br_fiscal_number
                            if self.move_id
                            and "l10n_br_fiscal_number" in self.move_id._fields
                            else ""),
        }

    def action_imprimir_recibo(self):
        """Gera o PDF do recibo a partir do backoffice."""
        self.ensure_one()
        return self.env.ref(
            "gz_emissao_rapida.action_report_recibo").report_action(self)

    @api.depends("partner_id", "valor", "create_date")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s — %s" % (
                rec.partner_id.name or "Sem identificação", reais(rec.valor))

    # ==================================================================
    # Fluxo principal
    # ==================================================================
    @api.model
    def gz_processar(self, link, dados):
        """Cria parceiro, fatura, pagamento e dispara a NFS-e.

        A ordem importa: o pagamento é registrado ANTES da emissão. Se a
        administração recusar ou demorar, o dinheiro já está lançado e o
        cliente sai com o recibo — a nota é reenviada depois. O inverso
        deixaria o caixa aberto esperando resposta de terceiro.
        """
        company = link.company_id

        # Validação também aqui, e não só no controlador: gz_processar é
        # chamável de outros lugares (MCP, script, teste), e o teto precisa
        # valer em todos eles. Repetir é barato; confiar num único ponto de
        # entrada é o tipo de suposição que envelhece mal.
        excedeu = company.gz_emissao_validar_valor(
            float(dados.get("valor") or 0))
        if excedeu:
            raise UserError(excedeu)

        # FIN-6: a mesma chave devolve o MESMO atendimento — nada é lançado de novo.
        chave = (dados.get("chave") or "").strip()[:64] or False
        if chave:
            ja = self._gz_do_envio(link, chave)
            if ja:
                return ja

        tipo = "recibo" if dados.get("tipo") == "recibo" else "nota"
        vals = {
            "link_id": link.id,
            "company_id": company.id,
            "tipo": tipo,
            "motivo_recibo": (dados.get("motivo") or "") if tipo == "recibo" else "",
            "descricao": dados.get("descricao") or "",
            "valor": float(dados.get("valor") or 0),
            "forma_pagamento": (dados.get("formas") or [{}])[0].get(
                "forma") or dados.get("forma") or "dinheiro",
            # Envio deixou de ser caixinha marcavel: se ha e-mail, vai
            # e-mail; se o WhatsApp esta ativo e ha telefone, vai
            # WhatsApp. Os campos permanecem como registro do que se
            # pretendia, uteis quando alguem perguntar por que nao
            # chegou.
            "enviar_email": bool(dados.get("email")),
            "enviar_whatsapp": bool(
                company.gz_emissao_whatsapp_ativo
                and dados.get("telefone")),
            "telefone": dados.get("telefone") or "",
            "currency_id": company.currency_id.id,
            "chave_envio": chave,
        }
        try:
            # Dois toques ao mesmo tempo: o segundo INSERT espera o primeiro terminar e esbarra no
            # índice único — devolve o atendimento do primeiro em vez de um erro.
            with self.env.cr.savepoint():
                registro = self.sudo().create(vals)
        except pg_errors.UniqueViolation:
            ja = chave and self._gz_do_envio(link, chave)
            if not ja:
                raise
            return ja
        if tipo == "recibo":
            registro.sudo().numero_recibo = registro._proximo_numero_recibo()

        # As formas vêm da tela como lista. Atendimento pago numa forma
        # só produz uma linha — o caminho de sempre, sem exceção no
        # código para o caso simples.
        formas = dados.get("formas") or [{
            "forma": dados.get("forma") or "dinheiro",
            "valor": registro.valor,
        }]
        registro.sudo().pagamento_ids = [
            (0, 0, {"forma": f.get("forma") or "dinheiro",
                    "valor": float(f.get("valor") or 0.0)})
            for f in formas if float(f.get("valor") or 0.0) > 0
        ]

        # FIX-5 (pacote 0811p; no 20, BUG-02): as formas eram conferidas só
        # em `_registrar_pagamento`, DEPOIS de a fatura ser lançada. A rota
        # capturava o UserError e a transação comitava a fatura órfã — o
        # paciente passava a dever o que pagou, e reenviar corrigido (chave
        # nova) criava a segunda fatura. Agora: confere antes de criar
        # qualquer coisa e, se algo falhar no meio, o savepoint desfaz
        # parceiro, fatura e pagamento; fica só o registro "erro", que
        # explica a tentativa.
        try:
            registro._gz_conferir_formas()
            with self.env.cr.savepoint():
                partner = registro._resolver_parceiro(dados)
                registro.partner_id = partner
                move = registro._criar_fatura(partner)
                registro.move_id = move
                registro._registrar_pagamento(move)
        except Exception as exc:  # noqa: BLE001
            _logger.exception("Emissão rápida: falha antes da nota")
            registro.sudo().write({"situacao": "erro",
                                   "mensagem_erro": str(exc)})
            raise

        # Recibo simples encerra aqui: o lançamento financeiro está feito,
        # apenas o documento fiscal não é emitido.
        if registro.tipo == "recibo":
            registro.sudo().situacao = "recibo"
            registro._gz_entregar_com_seguranca()
            return registro

        # A partir daqui o dinheiro já está lançado. Falha na emissão vira
        # pendência, não erro de atendimento.
        try:
            registro._emitir_nota(move)
            registro.sudo().situacao = "emitida"
        except Exception as exc:  # noqa: BLE001
            _logger.warning("Emissão rápida: nota não emitida — %s", exc)
            registro.sudo().write({"situacao": "erro",
                                   "mensagem_erro": str(exc)})
        registro._gz_entregar_com_seguranca()
        return registro

    @api.model
    def _gz_do_envio(self, link, chave):
        """O atendimento já criado por este envio (FIN-6), ou vazio."""
        return self.sudo().search([("link_id", "=", link.id), ("chave_envio", "=", chave)], limit=1)

    def _gz_entregar_com_seguranca(self):
        """Entrega o documento sem deixar o envio derrubar o atendimento.

        O pagamento já está lançado e o cliente está no balcão. Servidor
        de e-mail fora do ar é problema de infraestrutura — recusar por
        isso um atendimento que já aconteceu seria trocar um transtorno
        pequeno por um grande.

        A falha vai para `envio_status` e para o log, e alguém resolve
        depois.
        """
        self.ensure_one()
        try:
            self.gz_entregar_ao_cliente()
        except Exception:  # noqa: BLE001
            _logger.exception(
                "Emissão rápida: entrega ao cliente falhou no registro %s",
                self.id)

    @api.model
    def gz_cron_reprocessar_pendentes(self, minutos=15, limite=50):
        """Reenvia as notas que ficaram para trás.

        Se a Focus demora, cai, ou a resposta se perde, o registro fica
        em `recebido` ou `erro` e ninguém é avisado. Hoje a descoberta
        acontece pelo pior caminho possível: o cliente cobrando a nota
        dias depois.

        A carência de minutos existe porque emissão recém-tentada pode
        estar em processamento na Focus — reenviar em cima geraria
        duplicidade. Quinze minutos é folgado para o caminho normal e
        curto para o cliente.

        Cancelado nunca é reprocessado: emitir nota de atendimento
        desfeito seria criar documento fiscal do nada.

        ENG-04 / FIN-11 (avaliação de 11/11/2026): cada tentativa conta (`tentativas`) e a rotina
        para no `TETO_TENTATIVAS` — erro permanente não se resolve tentando, e cada tentativa
        anexava mais um JSON na fatura. A fila começa pelas MENOS tentadas: antes (`order="id"`),
        50 rejeições antigas ocupavam o lote para sempre e a nota de hoje não entrava.
        """
        limite_tempo = fields.Datetime.now() - timedelta(minutes=minutos)
        pendentes = self.sudo().search([
            ("tipo", "=", "nota"),
            ("situacao", "in", ["recebido", "erro"]),
            ("cancelado", "=", False),
            ("move_id", "!=", False),
            ("create_date", "<=", limite_tempo),
            ("tentativas", "<", self.TETO_TENTATIVAS),
        ], order="tentativas, id", limit=limite)

        for registro in pendentes:
            tentativa = registro.tentativas + 1
            try:
                registro._emitir_nota(registro.move_id)
                registro.sudo().write({"situacao": "emitida", "tentativas": tentativa})
                registro._gz_entregar_com_seguranca()
                _logger.info(
                    "Emissão rápida: nota do registro %s emitida na "
                    "retentativa automática.", registro.id)
            except Exception as exc:  # noqa: BLE001
                mensagem = str(exc)
                if tentativa >= self.TETO_TENTATIVAS:
                    mensagem = _("%(erro)s\n\nA retentativa automática parou depois de %(n)s "
                                 "tentativas. Corrija o motivo e use \"Reemitir\".") % {
                        "erro": mensagem, "n": tentativa}
                registro.sudo().write({"situacao": "erro", "mensagem_erro": mensagem,
                                       "tentativas": tentativa})
                _logger.warning(
                    "Emissão rápida: retentativa %s do registro %s falhou "
                    "de novo — %s", tentativa, registro.id, exc)
            # Commit por registro: uma falha no quinto não deve descartar
            # as quatro notas que já saíram.
            self.env.cr.commit()
        return len(pendentes)

    def _proximo_numero_recibo(self):
        """Sequência própria, no formato RC/AAAA/0001.

        Usa ``ir.sequence`` em vez de buscar o último e somar um. A busca
        parecia suficiente, mas duas emissões simultâneas — cenário real
        com cinco filiais atendendo ao mesmo tempo — leriam o mesmo
        "último" e gerariam o mesmo número. A sequência resolve isso no
        banco.

        Numeração separada da fiscal de propósito: recibo não é documento
        fiscal, e compartilhar sequência com a NFS-e sugeriria equivalência
        que não existe.
        """
        self.ensure_one()
        codigo = "gz.emissao.recibo.%s" % self.company_id.id
        Sequence = self.env["ir.sequence"].sudo()
        seq = Sequence.search([("code", "=", codigo),
                               ("company_id", "=", self.company_id.id)], limit=1)
        if not seq:
            seq = Sequence.create({
                "name": "Recibos — %s" % self.company_id.name,
                "code": codigo,
                "company_id": self.company_id.id,
                "prefix": "RC/%(year)s/",
                "padding": 4,
                "number_next": 1,
                # no_gap evita buracos na numeração: um recibo cancelado
                # deixando lacuna levantaria dúvida em auditoria.
                "implementation": "no_gap",
                # Reinicia a cada ano, como bloco de recibo de papel.
                "use_date_range": True,
            })
        return seq.next_by_id()

    # ------------------------------------------------------------------
    def _resolver_parceiro(self, dados):
        """Reaproveita o parceiro pelo documento; cria se for novo.

        Buscar pelo CPF/CNPJ evita duplicar cadastro quando a mesma pessoa
        volta — e ela volta, porque é atendimento recorrente.
        """
        self.ensure_one()
        Partner = self.env["res.partner"].sudo()
        documento = "".join(c for c in (dados.get("documento") or "")
                            if c.isdigit())
        nome = (dados.get("nome") or "").strip()

        if documento:
            # Comparação no banco, com o índice funcional de
            # res_partner_indice.py — e não em Python.
            #
            # O laço anterior carregava até 5.000 parceiros e comparava um
            # a um. Acima desse limite o cliente existente NÃO era
            # encontrado e virava cadastro duplicado, em silêncio, pelo
            # próprio código escrito para evitar duplicidade. E o número
            # de parceiros de uma clínica passa de 5.000 sem que ninguém
            # comemore a data.
            #
            # A rota de busca do controlador já tinha sido corrigida
            # assim; a correção não havia chegado aqui, que é justamente
            # onde a duplicidade nasce.
            self.env.cr.execute(
                """
                SELECT id FROM res_partner
                 WHERE vat IS NOT NULL
                   AND regexp_replace(vat, '\\D', '', 'g') = %s
                 ORDER BY id
                 LIMIT 1
                """,
                (documento,),
            )
            linha = self.env.cr.fetchone()
            if linha:
                p = Partner.browse(linha[0])
                # Contato é atualizado; nome e endereço, não.
                #
                # Se a pessoa informou telefone ou e-mail diferente, é
                # porque mudou — vale gravar. Já o nome alterado costuma
                # ser erro de digitação no balcão, e sobrescrever
                # corromperia o cadastro sem ninguém perceber.
                atualizar = {}
                if dados.get("email") and dados["email"] != p.email:
                    atualizar["email"] = dados["email"]
                if dados.get("telefone") and dados["telefone"] != p.phone:
                    atualizar["phone"] = dados["telefone"]
                if atualizar:
                    p.write(atualizar)
                return p

        if not nome:
            raise UserError(_("Informe o nome do tomador."))

        # Validação do dígito verificador ANTES de criar o cadastro.
        #
        # Sem ela, um CPF com um dígito trocado não encontra ninguém,
        # cria um cadastro paralelo do mesmo paciente e segue para a
        # NFS-e — onde a prefeitura pode recusar, com o pagamento já
        # lançado e o cliente indo embora.
        #
        # O erro sai aqui, e não na constraint do l10n_br_base, por dois
        # motivos: a mensagem é entendível por quem está no balcão, e a
        # constraint pode estar desligada pelo parâmetro
        # `l10n_br_base.disable_cpf_cnpj_validation` sem que ninguém da
        # recepção saiba.
        if documento and not gz_documento_valido(documento):
            raise UserError(_(
                "O %(tipo)s informado não é válido: %(numero)s\n\n"
                "Confira os números com o documento do cliente. Se "
                "estiverem certos, deixe o campo em branco e emita "
                "identificando apenas pelo nome."
            ) % {"tipo": "CNPJ" if len(documento) == 14 else "CPF",
                 "numero": documento})

        vals = {
            "name": nome,
            "vat": documento or False,
            "is_company": len(documento) == 14,
            "email": dados.get("email") or False,
            "phone": dados.get("telefone") or False,
            "comment": "Criado pela tela de emissão rápida.",
        }
        cidade = (dados.get("cidade") or "").strip()
        if cidade:
            City = self.env["res.city"].sudo()
            municipio = City.search([("name", "=ilike", cidade)], limit=1)
            if municipio:
                vals.update(city_id=municipio.id, city=municipio.name,
                            state_id=municipio.state_id.id,
                            country_id=municipio.country_id.id)
            else:
                vals["city"] = cidade
        if dados.get("cep"):
            vals["zip"] = dados["cep"]
        return Partner.create(vals)

    def _criar_fatura(self, partner):
        """Fatura de cliente com o serviço padrão da empresa."""
        self.ensure_one()
        company = self.company_id
        produto = company.gz_emissao_produto_id
        if not produto:
            raise UserError(_(
                "A empresa %s não tem serviço padrão configurado para a "
                "emissão rápida."
            ) % company.name)

        diario = self.env["account.journal"].sudo().search([
            ("type", "=", "sale"), ("company_id", "=", company.id),
        ], limit=1)
        if not diario:
            raise UserError(_("Nenhum diário de vendas em %s.") % company.name)

        # A descrição digitada complementa a do produto: o operador escreve
        # o que foi prestado, e a nota fiscal diz isso ao tomador.
        rotulo = produto.name
        if self.descricao:
            rotulo = "%s — %s" % (produto.name, self.descricao)

        move = self.env["account.move"].sudo().with_company(company).create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "journal_id": diario.id,
            "company_id": company.id,
            "invoice_date": self._gz_hoje(),
            "invoice_line_ids": [(0, 0, {
                "product_id": produto.id,
                "name": rotulo,
                "quantity": 1,
                "price_unit": self.valor,
            })],
        })
        move.action_post()
        return move

    def _gz_conferir_formas(self):
        """Confere as formas de pagamento ANTES de qualquer lançamento.

        Devolve ``[(linha, diário)]``. Recusa (UserError) quando não há
        forma, quando a soma não fecha com o valor do atendimento ou quando
        uma forma não tem diário — tudo o que antes só era descoberto
        depois de a fatura estar lançada (FIX-5). Chamada por
        ``gz_processar`` antes de criar a fatura e de novo por
        ``_registrar_pagamento`` (uma regra só, dois portões).
        """
        self.ensure_one()
        linhas = self.pagamento_ids
        if not linhas:
            raise UserError(_(
                "Nenhuma forma de pagamento informada para este "
                "atendimento."))

        moeda = self.company_id.currency_id
        soma = sum(linhas.mapped("valor"))
        if moeda.compare_amounts(soma, self.valor) != 0:
            raise UserError(_(
                "A soma das formas de pagamento (R$ %(soma).2f) não "
                "fecha com o valor do atendimento (R$ %(total).2f). "
                "Diferença de R$ %(dif).2f."
            ) % {"soma": soma, "total": self.valor,
                 "dif": abs(soma - self.valor)})

        # Os diários são conferidos ANTES de qualquer lançamento. Achar
        # que falta diário depois de já ter baixado duas das três formas
        # deixaria a fatura meio paga, e desfazer isso é bem pior do que
        # recusar antes de começar.
        planos = []
        for linha in linhas:
            diario = self.company_id.gz_emissao_diario(linha.forma)
            if not diario:
                raise UserError(_(
                    "Nenhum diário configurado para a forma '%s' em %s."
                ) % (linha.forma, self.company_id.name))
            planos.append((linha, diario))

        return planos

    def _registrar_pagamento(self, move):
        """Baixa a fatura, uma vez por forma de pagamento.

        Cada forma vira um ``account.payment`` no diário dela, e os
        vários conciliam contra a MESMA fatura — que fecha quando a soma
        bate. Não há ramo especial para pagamento dividido: o diário é
        que decide a conta de destino, e por isso o dinheiro entra no
        caixa na hora enquanto o cartão fica em recebimentos pendentes
        esperando o repasse da adquirente.

        A soma é conferida contra o total ANTES de lançar qualquer
        coisa (`_gz_conferir_formas`, também chamada por `gz_processar`
        antes de criar a fatura). Baixa parcial silenciosa deixaria a
        fatura em aberto com o cliente já tendo pago e ido embora — e
        ninguém descobriria até a cobrança sair.
        """
        self.ensure_one()
        planos = self._gz_conferir_formas()

        hoje = self._gz_hoje()
        for linha, diario in planos:
            registrador = self.env[
                "account.payment.register"].sudo().with_context(
                active_model="account.move", active_ids=move.ids,
            ).create({
                "journal_id": diario.id,
                "amount": linha.valor,
                "payment_date": hoje,
            })
            criados = registrador._create_payments()
            linha.sudo().payment_id = criados[:1]

    def _emitir_nota(self, move):
        """Dispara a NFS-e chamando o cliente diretamente.

        O fluxo normal passa pelo wizard de "Imprimir e enviar", que é
        interativo e espera um diálogo. Aqui não há diálogo: o operador
        clicou em Emitir e o cliente está esperando. Por isso chamamos os
        mesmos métodos que o wizard chamaria, sem a camada de interface.
        """
        self.ensure_one()
        move = move.sudo()
        if "l10n_br_fiscal_state" not in move._fields:
            raise UserError(_(
                "Módulo de emissão fiscal não está instalado nesta base."))

        ref = move._get_fiscal_ref()
        payload = move._prepare_nfse_payload()
        cliente = move.company_id._get_fiscal_api_client()

        # Registra o que foi enviado antes de saber o resultado — é este
        # arquivo que explica uma eventual rejeição.
        move._anexar_payload_enviado(ref, payload)

        cliente.emit_nfse(ref, payload)
        move.write({
            "l10n_br_fiscal_ref": ref,
            "l10n_br_fiscal_state": "pending",
        })

        # A administração costuma levar alguns segundos. Uma consulta
        # imediata frequentemente já traz a autorização; se não trouxer, o
        # cron do módulo de emissão cuida do resto.
        try:
            move.action_fiscal_consult()
        except Exception as exc:  # noqa: BLE001
            _logger.info("Emissão rápida: consulta imediata não concluiu (%s)",
                         exc)

    # ==================================================================
    # Reenvio
    # ==================================================================
    def action_reemitir(self):
        """Tenta emitir de novo uma nota que falhou.

        O pagamento já está lançado; aqui só a nota é refeita.
        """
        for rec in self:
            if not rec.move_id:
                raise UserError(_("Sem fatura vinculada."))
            try:
                with self.env.cr.savepoint():
                    rec._emitir_nota(rec.move_id)
                rec.write({"situacao": "emitida", "mensagem_erro": False})
            except Exception as exc:  # noqa: BLE001
                # savepoint acima: sem ele, um erro de BANCO na emissão
                # deixaria a transação abortada, e esta escrita — que
                # registra o motivo da falha para o operador — falharia
                # também. O usuário veria "transação abortada" em vez da
                # mensagem da SEFAZ.
                #
                # O raise no fim é deliberado: a emissão falhou e o
                # usuário precisa saber. O que muda é que agora a
                # mensagem chega.
                rec.write({"situacao": "erro", "mensagem_erro": str(exc)})
                raise
        return True

    def action_abrir_fatura(self):
        self.ensure_one()
        if not self.move_id:
            raise UserError(_("Sem fatura vinculada."))
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": self.move_id.id,
            "view_mode": "form",
        }
