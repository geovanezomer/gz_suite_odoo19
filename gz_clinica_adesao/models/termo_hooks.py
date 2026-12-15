# -*- coding: utf-8 -*-
"""Ganchos do autoatendimento no termo (`gz.contrato`).

Fundação do upgrade do autoatendimento (onda a0, 15/10/2026): uma classe só, com o `write`
que vinha de `adesao.py` (GzContratoAdesao) e o `_gz_eh_adesao` que vinha de `edicao.py`
(GzContratoEdicao). Tarefa AD2E (onda a2, decisao_admin §1.3 "uma porta só", §2.6):

* **entrega do link** (`_gz_sign_entrega_propria`): termo de pedido ABERTO do autoatendimento —
  o `gz_sign` não gera token nem manda o link dele (sem o rodapé da unidade e fora da fila); o
  associado recebe o link pessoal do pedido pela fila ("recebido", "assinar") e o token do
  `gz_sign` só nasce no clique (`/adesao/assinar`). Assim o link que chegou pelo WhatsApp não
  morre no "Assinar agora" (A2). Termo que não é do pedido segue o caminho de sempre;
* **WhatsApp do gz_sign** (`_gz_sign_whatsapp`): o código de assinatura e o aviso de cancelamento
  de um termo do autoatendimento levam o nome público da unidade (não a razão social, a4) e o
  rodapé do processo dela, com a finalidade "processo" enquanto o pedido está aberto;
* **recusado ou vencido** (`write`, `_gz_sign_vencido`): o pedido volta à conferência com o alerta
  (`_gz_termo_problema`); assinado tudo, "em aprovação" pela fila;
* **atividade do termo** (`_gz_responsaveis_atividade`): os responsáveis da unidade do pedido, uma
  tarefa para cada (obra 0512, correção 1, REV-Q58);
* **página de termos** (`_gz_termos_pagina_info`, `_gz_termos_pagina_busca`): nº AUT e situação.
"""
import logging

from odoo import _, api, fields, models
from odoo.tools import html_escape

from .edicao import ESTADOS_ABERTOS
from .higiene import juntar, primeiro_nome_seguro
from odoo.addons.gz_clinica.models.contato_troca import MARCA_TROCA
from odoo.addons.gz_clinica.models.gz_marcas import gz_marca
from odoo.addons.gz_base.models.gz_extensao import gz_despacho

_logger = logging.getLogger(__name__)

#: o pedido ainda em andamento (o termo nasce e sai com o pedido ainda "identificada", no envio)
ESTADOS_DO_TERMO = ("identificada",) + ESTADOS_ABERTOS
#: os tipos de termo que o autoatendimento gera (efeito do tipo)
EFEITOS_DO_PEDIDO = ("adesao", "inclusao")
#: situação do pedido na página de termos assinados (decisao_admin §2.6)
SITUACAO_NA_PAGINA = {"concluida": "aprovado", "cancelada": "nao_aprovado"}


def _com_nome_publico(texto, razao, publico):
    """`texto` com o nome público da unidade onde o `gz_sign` pôs a razão social. Uma ocorrência
    do nome público que já está no texto não é tocada (a razão social pode ser parte dele:
    "Convsul" → "Convsul Criciúma"), nem vira "Convsul Criciúma Criciúma"."""
    razao, publico = (razao or "").strip(), (publico or "").strip()
    if not texto or not razao or not publico or razao == publico:
        return texto
    if publico in razao:
        return texto.replace(razao, publico)
    marcador = "\x00"
    return texto.replace(publico, marcador).replace(razao, publico).replace(marcador, publico)


class GzContratoAutoatendimento(models.Model):
    _inherit = "gz.contrato"

    def _gz_eh_adesao(self):
        self.ensure_one()
        tipo = self.env.ref("gz_contratos_clinica.tipo_termo_adesao", raise_if_not_found=False)
        return bool(tipo) and self.tipo_id == tipo

    # ── De qual pedido é este termo ─────────────────────────────────────
    def _gz_do_pedido(self, adesao):
        """O termo é DESTE pedido? Ligado nele (principal ou complementar) ou, enquanto ainda não
        foi ligado (o termo nasce e sai no meio do envio), o termo de adesão/inclusão da família
        do pedido que traz os dependentes dele — ou a adesão do titular, no cadastro novo. Termo
        da família que a recepção gerou para OUTRO dependente não é do pedido."""
        self.ensure_one()
        contrato, adesao = self.sudo(), adesao.sudo()
        if contrato in (adesao.termo_ids | adesao.contrato_id):
            return True
        if not adesao.titular_vinculo_id or contrato.vinculo_id != adesao.titular_vinculo_id \
                or contrato.tipo_id.efeito not in EFEITOS_DO_PEDIDO:
            return False
        if contrato.dependente_vinculo_ids & adesao.vinculo_ids:
            return True
        return adesao.tipo == "cadastro" and contrato._gz_eh_adesao() \
            and not contrato.dependente_vinculo_ids - adesao.vinculo_ids

    def _gz_adesoes_do_termo(self, abertas=True):
        """Os pedidos do autoatendimento destes termos (`sudo`): o do contexto `gz_adesao_id` (quem
        gerou o termo e o mandou), depois os que têm o termo (`contrato_id`/`termo_ids`), depois
        pela família (`_gz_do_pedido`). `abertas`: só os em andamento (identificada, aguardando
        assinatura, pendente)."""
        Adesao = self.env["gz.clinica.adesao"].sudo()
        if not self:
            return Adesao
        estados = ESTADOS_DO_TERMO if abertas else None
        resultado = Adesao
        do_contexto = Adesao.browse(self.env.context.get("gz_adesao_id") or []).exists()
        ligados = Adesao.search(["|", ("contrato_id", "in", self.ids), ("termo_ids", "in", self.ids)])
        familias = self.sudo().vinculo_id
        pela_familia = Adesao.search([
            ("titular_vinculo_id", "in", familias.ids),
            ("estado", "in", ESTADOS_DO_TERMO)]) if familias else Adesao
        for contrato in self:
            achou = (do_contexto | ligados | pela_familia).filtered(
                lambda a, c=contrato: (estados is None or a.estado in estados) and c._gz_do_pedido(a))
            if do_contexto and do_contexto in achou:
                achou = do_contexto
            elif achou & ligados:
                achou = achou & ligados
            resultado |= achou
        return resultado

    # ── Termo assinado, recusado ou vencido ────────────────────────────
    def write(self, vals):
        res = super().write(vals)
        estado = vals.get("estado")
        if estado == "assinado":
            for contrato in self:
                pedidos = contrato._gz_adesoes_do_termo()
                pedidos._gz_termo_assinado(contratos=contrato.sudo())
                pedidos._gz_avisar_em_aprovacao()
        elif estado == "recusado":
            for contrato in self:
                contrato._gz_adesoes_do_termo()._gz_termo_problema(contrato.sudo(), "recusado")
        if estado and not gz_marca(self.env, "gz_sem_crm"):
            # FD1 (1710d): a situação do termo decide o estágio do lead ("Assinatura" ou "Em
            # conferência"): depois de tudo o que a troca fez no pedido, o CRM fica em dia — também
            # quando a troca não mexe no pedido (termo complementar cancelado, termo novo).
            # `gz_sem_crm`: o mesmo freio do `write` do pedido (migrações que não mexem no CRM).
            self._gz_adesoes_do_termo()._gz_crm_sincronizar()
        return res

    def _gz_termo_envio_falhou(self, motivo):
        """FE2 (1910a, E1-M1): o termo do pedido não saiu (ex.: a unidade sem telefone nem e-mail
        para o canal do encarregado) — o erro ficava só no `envio_erro` e no log, e o associado
        esperava um link que não vinha. Agora a equipe da unidade sabe.

        FE3 (E2-4): parte do PRÓPRIO envio (o gancho da ponte, em `sudo`, com o texto do erro do
        servidor), não de qualquer gravação de `envio_erro` — a recepção gravava o campo pelo RPC
        e o texto dela entrava na atividade, dentro da frase do sistema."""
        resultado = super()._gz_termo_envio_falhou(motivo)
        for contrato in self:
            contrato._gz_adesoes_do_termo()._gz_termo_nao_gerado(contrato.sudo(), motivo)
        return resultado

    def _gz_sign_vencido(self, pedido):
        """Prazo de assinatura vencido. Termo de pedido aberto: o pedido volta à conferência com o
        alerta e a tarefa da equipe da unidade (`_gz_termo_problema`) — a atividade genérica do
        contrato não nasce. Sem pedido aberto: como sempre. FE3 (E2-1): só o pedido de assinatura
        DO termo (`request_id`) — o de outro documento não mexe no pedido do autoatendimento."""
        for contrato in self._gz_pedido_do_contrato(pedido):
            adesoes = contrato._gz_adesoes_do_termo().filtered(
                lambda a: a.estado in ESTADOS_ABERTOS)
            if adesoes:
                adesoes._gz_termo_problema(contrato.sudo(), "vencido")
            else:
                super(GzContratoAutoatendimento, contrato)._gz_sign_vencido(pedido)

    # ── Ganchos do gz_sign (AD1S): a entrega do link e o WhatsApp ──────
    def _gz_sign_entrega_propria(self, pedido, signatarios, reenvio=False, lembrete=False):
        """O link do termo de pedido ABERTO é do autoatendimento: devolve True e o `gz_sign` não
        gera token, não manda e-mail nem WhatsApp e não carimba o envio (decisao_admin §1.3).

        * envio do termo: nada a fazer aqui — o pedido manda "recebido" (envio, alteração) ou
          "assinar" (termo novo) pela fila;
        * reenvio (a pessoa, a recepção, a tela de Assinaturas): "assinar" pela fila, com o link
          pessoal; prazo prorrogado e reenviado: o alerta de vencido some;
        * lembrete do `gz_sign` (termo carimbado antes desta versão): nada — o lembrete é o do
          autoatendimento (`assinar_lembrete`);
        * reentrega DENTRO da troca de contato (a marca do núcleo `gz_contato_troca`: a ponte
          `gz_contratos_clinica` troca o contato do signatário e reentrega o link): nada na fila —
          o "assinar" dessa troca é UM só, o do pedido (`_gz_contato_trocado_no_pedido`: manual,
          ao contato novo, depois de as credenciais do pedido caírem). Obra 0811, N2b.
        Signatário que não é o titular do pedido (ou termo sem pedido aberto): None, e o `gz_sign`
        entrega como sempre."""
        self.ensure_one()
        adesao = self._gz_adesoes_do_termo()[:1]
        if not adesao or signatarios.filtered(lambda s: s.partner_id != adesao.titular_id):
            return None
        if lembrete or not reenvio:
            return True
        if adesao.estado in ESTADOS_ABERTOS:
            if adesao.termo_alerta == "vencido" and pedido.state == "enviado" \
                    and not adesao._gz_termo_com_problema()[1]:
                adesao._gz_voltar_a_assinatura(self.env._(
                    "Prazo de assinatura do termo %s prorrogado e reenviado: aguardando a "
                    "assinatura.", self.display_name))
            if gz_marca(self.env, MARCA_TROCA):
                return True
            adesao._gz_avisar("assinar", chave="assinar:%s:%s" % (
                pedido.id, fields.Datetime.to_string(self.env.cr.now())))
        return True

    def _gz_sign_whatsapp(self, pedido, texto, origem):
        """Todo WhatsApp do `gz_sign` sobre um termo do autoatendimento (código de assinatura,
        aviso de cancelamento) leva o nome público da unidade do pedido no lugar da razão social
        e o rodapé do processo dela; com o pedido em andamento, a finalidade é "processo" (o
        opt-out de divulgação não barra o código de quem está assinando). Termo sem pedido: o
        texto e a finalidade de sempre.

        O `gz_sign` preenche `{empresa}` com a razão social da empresa do pedido de assinatura
        ("My Company: seu código…"); quem assina conhece a unidade pelo nome público
        (`_gz_adesao_nome_unidade`, o mesmo do rodapé) — auditoria 16/10, achado 12."""
        self.ensure_one()
        adesao = self._gz_adesoes_do_termo(abertas=False).sorted("id")[-1:]
        if not adesao:
            return texto, "geral"
        empresa = adesao._gz_empresa()
        texto = _com_nome_publico(texto, pedido.sudo().company_id.name,
                                  empresa._gz_adesao_nome_unidade())
        finalidade = "processo" if adesao.estado in ESTADOS_DO_TERMO else "geral"
        return texto + empresa._gz_adesao_rodape(), finalidade

    @gz_despacho
    def _gz_responsaveis_atividade(self):
        """Termo de um pedido do autoatendimento: a tarefa (assinatura vencida, efeito que falhou)
        vai aos responsáveis da unidade do pedido — no site, quem criou o termo é o Usuário
        Público —, UMA para CADA um (obra 0512, correção 1, Q58; antes, só o 1º). Sem
        responsável interno ativo: `super` — a ponte `gz_contratos_clinica` (a regra única da
        unidade do vínculo; sem vínculo, o padrão do `gz_contratos`). Obra 2811 (F2.2): o filtro
        de quem pode receber é o mesmo da regra única
        (`res.company._gz_adesao_responsaveis_validos`)."""
        self.ensure_one()
        adesao = self._gz_adesoes_do_termo(abertas=False).sorted("id")[-1:]
        if adesao:
            usuarios = adesao._gz_empresa()._gz_adesao_responsaveis_validos()
            if usuarios:
                return usuarios.with_env(self.env)
        return super()._gz_responsaveis_atividade()

    # ── Página dos termos assinados (gz_contratos_clinica, AD1P) ───────
    def _gz_termos_pagina_info(self):
        """Com o nº AUT do pedido e a situação DELE: aprovado, não aprovado (encerrado) ou em
        conferência. Termo sem pedido: o padrão."""
        info = super()._gz_termos_pagina_info()
        if not self:
            return info
        for contrato_id, pedido in self._gz_pedidos_da_pagina().items():
            info[contrato_id] = {"pedido": pedido.name or False,
                                 "situacao": SITUACAO_NA_PAGINA.get(pedido.estado, "conferencia")}
        return info

    def _gz_pedidos_da_pagina(self):
        """{id do termo: o pedido do autoatendimento dele} (`sudo`) — o pedido que tem o termo
        (`contrato_id`/`termo_ids`); com mais de um, o mais novo vence. Termo sem pedido (o do
        balcão): fora do dicionário. Uma consulta para todos. Usado pela situação da página e, FG1,
        pelo WhatsApp e pelas Notas da aba dos assinados."""
        if not self:
            return {}
        pedidos = self.env["gz.clinica.adesao"].sudo().search(
            ["|", ("contrato_id", "in", self.ids), ("termo_ids", "in", self.ids)], order="id")
        por_termo = {}
        for pedido in pedidos:                         # o mais novo vence
            for contrato in (pedido.termo_ids | pedido.contrato_id) & self:
                por_termo[contrato.id] = pedido
        return por_termo

    @api.model
    def _gz_termos_pagina_busca(self, texto):
        """A busca também acha o termo pelo nº do pedido (AUT/…)."""
        dominio = super()._gz_termos_pagina_busca(texto)
        texto = (texto or "").strip()[:100]
        if len(texto) < 3:
            return dominio
        pedidos = self.env["gz.clinica.adesao"].sudo().search([("name", "ilike", texto)], limit=50)
        termos = (pedidos.termo_ids | pedidos.contrato_id).ids
        if not termos:
            return dominio
        if not dominio:
            return [("id", "in", termos)]
        return ["|", ("id", "in", termos)] + dominio

    # ── A 2ª via ao associado (obra 0811, N2b: momento `segunda_via`, PRD §5-A5) ──
    def _gz_adesao_nome_da_copia(self):
        """Como a mensagem chama este termo: "contrato de adesão", "termo de inclusão de Gabriel",
        "termo de exclusão de Clara", "termo de cancelamento", "aditivo (troca de UC)" ou
        "aditivo de dados" — dos dependentes, só o primeiro nome."""
        self.ensure_one()
        termo = self.sudo()
        nomes = juntar([(primeiro_nome_seguro(nome) or "").capitalize()
                         for nome in termo.dependente_vinculo_ids.paciente_id.mapped("name")])
        efeito = termo.tipo_id.efeito
        if efeito == "adesao":
            return _("contrato de adesão")
        if efeito == "inclusao":
            return _("termo de inclusão de %s") % nomes if nomes else _("termo de inclusão")
        if efeito == "exclusao":
            return _("termo de exclusão de %s") % nomes if nomes else _("termo de exclusão")
        if efeito == "cancelamento":
            return _("termo de cancelamento")
        if efeito == "aditivo":
            dados = termo.gz_aditivo_dados if isinstance(termo.gz_aditivo_dados, dict) else {}
            return _("aditivo (troca de UC)") if dados.get("uc") else _("aditivo de dados")
        return (termo.tipo_id.name or _("termo")).lower()


class GzAdesaoTermoNaoGerado(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_termo_nao_gerado(self, contrato, erro):
        """FE2 (1910a, E1-M1): o termo do pedido não foi gerado/enviado — nota no pedido (aos
        responsáveis da unidade) e UMA atividade a cada responsável ("Termo não gerado: <titular>"),
        sem duplicar: a mesma atividade aberta só ganha o texto novo."""
        tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
        raiz = self.env.ref("base.partner_root").id
        for rec in self.sudo():
            resumo = rec._gz_resumo_termo_nao_gerado()
            # FE3 (Ce2-M2): o recado diz o caminho que DE FATO destrava quem o recebe — o dado da
            # unidade (Empresas) é do administrador; depois, a própria equipe gera o termo pelo
            # pedido ("Gerar novo termo" aceita o termo que não saiu).
            texto = _("O termo %(t)s deste pedido não foi gerado: %(e)s Depois de corrigido (o "
                      "cadastro da unidade, em Empresas, é do administrador), use \"Gerar novo "
                      "termo\" neste pedido: o termo sai e o associado recebe o link para "
                      "assinar. Enquanto isso, ele não tem o que assinar.") % {
                "t": contrato.display_name, "e": erro}
            responsaveis = rec._gz_empresa()._gz_adesao_responsaveis()
            abertas = rec.activity_ids.filtered(lambda a, r=resumo: a.summary == r)
            if not abertas:
                rec.message_post(body=html_escape(texto), subject=_("Termo não gerado"),
                                 message_type="notification", subtype_xmlid="mail.mt_comment",
                                 partner_ids=responsaveis.partner_id.ids, author_id=raiz)
            for usuario in responsaveis:
                existente = abertas.filtered(lambda a, u=usuario: a.user_id == u)
                if existente:
                    existente.write({"note": html_escape(texto)})
                    continue
                rec.activity_schedule(activity_type_id=tipo.id if tipo else False,
                                      summary=resumo, note=html_escape(texto),
                                      user_id=usuario.id,
                                      date_deadline=rec._gz_empresa()._gz_hoje())
        return True

    def _gz_resumo_termo_nao_gerado(self):
        self.ensure_one()
        return _("Termo não gerado: %s") % (self.sudo()._gz_resumo()["titular"] or self.name)
