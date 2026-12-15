# -*- coding: utf-8 -*-
"""As leituras da Gestão de Contratos: abas, BUSCAR, ficha do pedido e histórico (R1).

Tudo aqui roda DEPOIS da porta (`gz.recepcao.porta`), em `sudo`, com o domínio da unidade escolhida
e o ambiente limpo da porta (`_gz_ambiente`). O que sai daqui para a página são dicionários com uma
LISTA FIXA de chaves (texto já formatado; FR6, dono 24/10: CPF e celular INTEIROS — só o relatório da
cooperativa mascara) — nunca um registro: o template não alcança campo nenhum além do que está
escrito aqui.

**As abas** (guia §4; protótipo; F3: "Contratos parados" sai da recepção e fica no CRM):

* **Para conferir**: pedido "Pendente de conferência" da unidade com tudo assinado e os documentos
  — o complemento exato do "parado" do autoatendimento (`_gz_parado_dominio`); o mais urgente
  primeiro (atrasado, depois o prazo); "NOVO" desde o último acesso da recepcionista à unidade;
  as etiquetas são os alertas que o autoatendimento já grava (texto, mascarado).
* **Esperando o associado**: quem JÁ assinou e deve algo — os documentos (cadastro novo sem as fotos
  exigidas ou com documento pedido), "vai trazer na recepção" (`docs_escolha`) ou a reassinatura
  (termo a assinar de novo, recusado ou vencido, num pedido que já tem termo assinado). Quem nunca
  assinou é do CRM. O "próximo lembrete" depende do gancho H5 do P1 (`_gz_lembrete_previsto`) e
  fica para a integração.
* **Ligar**: mensagem ao associado não entregue (`aviso_falhou`), com o que não chegou.
* **Resolvidos (30 dias)**: aprovado nos últimos 30 dias, ou encerrado (pedido que chegou a ser
  enviado), com quem resolveu e quando — do rastreio do campo "estado" no chatter. Sem fotos.

**BUSCAR** (F9): nome com 3 letras ou mais, CPF completo ou UC; só a unidade escolhida (decisão 6
do parecer 07: nunca "está ativo na unidade X"). Vínculos do convênio da unidade (o convênio sem
filial vale em todas — `convenio_company_id` vazio) e pedidos abertos da unidade. Nunca telefone
nem dado de saúde. O texto buscado não é gravado em lugar nenhum.
"""
import re
from datetime import timedelta

import pytz

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO, TERMO_FORA, cpf_valido, \
    so_digitos
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS
from odoo.addons.whatsapp_mkt.models.wl_provider import modo_restrito
from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro, primeiro_nome_seguro, \
    texto_seguro
from odoo.addons.gz_clinica_adesao.models.mensagens import MOMENTOS
from odoo.addons.gz_sign.models.gz_sign_seguranca import gz_sign_fone_legivel

#: os resultados da ligação (a tela "Ligar", FR8): os três botões e os dois links discretos
#: ("Número errado" e "Caixa postal" contam como "não atendeu")
RESULTADOS_LIGACAO = (("fechou", "Atendeu e fechamos o contrato"),
                      ("declinou", "Atendeu e declinou do contrato"),
                      ("nao_atendeu", "Não atendeu, nova tentativa amanhã"),
                      ("numero_errado", "Número errado"), ("caixa_postal", "Caixa postal"))
#: na retenção (o associado pediu o cancelamento)
RESULTADOS_RETENCAO = (("manteve", "Manteve o contrato"),
                       ("mantem_cancelamento", "Mantém o cancelamento"),
                       ("nao_atendeu", "Não atendeu, nova tentativa amanhã"),
                       ("numero_errado", "Número errado"), ("caixa_postal", "Caixa postal"))
#: como cada resultado aparece em "N tentativas: …" (os antigos, "atendeu", do registro também)
ROTULOS_TENTATIVA = {"atendeu": "atendeu", "fechou": "fechou o contrato", "declinou": "declinou",
                     "nao_atendeu": "não atendeu", "numero_errado": "número errado",
                     "caixa_postal": "caixa postal", "manteve": "manteve o contrato",
                     "mantem_cancelamento": "mantém o cancelamento"}
#: "Não atendeu" de verdade (o resto é "atendeu")
NAO_ATENDEU = ("nao_atendeu", "numero_errado", "caixa_postal")
POR_PAGINA = 50
PAGINA_MAXIMA = 100000
RESOLVIDOS_DIAS = 30
BUSCA_MAX = 20
BUSCA_TEXTO_MAX = 100
ALERTA_MAX = 160
ETIQUETAS_NA_LISTA = 3
HISTORICO_MAX = 50
ABAS = ("conferir", "esperando", "ligar", "resolvidos")
#: FR15 (26/10/2026, dono): o "Esperando o associado" é SÓ o que ainda não foi assinado
#: obra 0811 (L2): os rótulos curtos do mockup nos chips (as chaves não mudam)
FILTROS_ESPERANDO = (("todos", "Todos"), ("celular", "Celular"),
                     ("reassinatura", "Reassinatura"),
                     # FR9: o contrato salvo para assinatura em papel
                     ("papel", "Em papel"))
#: FR8: "Para conferir" filtrado pelo cartão "N vencidos" do "Meu dia". FR15: o assinado SEM as
#: fotos também é "Para conferir" (a recepção pede, sobe na ficha, confere e aprova)
FILTROS_CONFERIR = (("todos", "Todos"), ("prontos", "Prontos"),
                    ("fotos", "Faltam fotos"), ("vencidos", "Vencidos"))
#: obra 0811 (L2): "Concluídos" (30 dias) separado em aprovados e encerrados (o mockup)
FILTROS_CONCLUIDOS = (("todos", "Todos"), ("aprovados", "Aprovados"), ("encerrados", "Encerrados"))
FILTROS_ABA = {"esperando": FILTROS_ESPERANDO, "conferir": FILTROS_CONFERIR,
               "resolvidos": FILTROS_CONCLUIDOS}
#: as fotos que a área mostra: a lista branca (os campos de `FOTOS` do autoatendimento)
FOTOS_DA_AREA = ("foto_conta", "foto_documento", "foto_documento_verso", "foto_selfie")
ROTULO_FOTO = {"foto_conta": "Conta de luz", "foto_documento": "Documento",
               "foto_documento_verso": "Verso do RG", "foto_selfie": "Selfie"}
TIPO_DOCUMENTO = {"cnh": "CNH", "rg": "RG", "cin": "CIN"}
#: o checklist da conferência (protótipo, 21/10/2026): texto, foto que acompanha, dados destacados
CHECKLIST = (
    ("Nome do titular confere com o documento", "foto_documento", "nome"),
    ("CPF e nascimento conferem com o documento", "foto_documento", "cpf nasc"),
    ("Conta de luz está no nome do titular", "foto_conta", "nome"),
    ("A UC digitada confere com a conta de luz", "foto_conta", "uc"),
    ("Endereço confere com a conta de luz", "foto_conta", "end"),
    ("Fotos legíveis, sem cortes nem reflexo", "", ""),
)
#: V4 (dono, 09/11 após 20:15 — como antes da obra, c0735d9): o item do checklist que se confere
#: REDIGITANDO os 4 últimos números da UC que a atendente lê na conta de luz (o servidor confere no
#: Aprovar). A UC digitada continua inteira na ficha (V3). Sem a trava das "5 UCs erradas".
ITEM_UC = 4
#: R2: a inclusão de dependente (titular já associado, sem fotos) — o que se confere
#: 2611b (dono, 02/11): UM item. A relação com o titular não se confere (qualquer vínculo serve) e
#: "CPF em outra família"/"pedido repetido" o SERVIDOR já barra — a linha em "Conferir na recepção"
#: trava o Aprovar e aparece em "Resolver antes de aprovar"; o pedido repetido não chega a ser
#: enviado (A5). Um item que o sistema garante treinava a marcar sem ler.
CHECKLIST_INCLUSAO = (
    ("Conferi com atenção o nome, a idade e o CPF de cada dependente", "", "deps"),
)
_ESPACOS = re.compile(r"\s+")


def cpf_formatado(cpf):
    """FR6: "390.533.447-05" (a área mostra o CPF inteiro; só o relatório da cooperativa mascara);
    "" se não tem 11 dígitos."""
    digitos = so_digitos(cpf)
    if len(digitos) != 11:
        return ""
    return "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])


def cpf_completo(texto):
    """11 dígitos, só com pontuação de CPF (a regra da busca da página dos termos)."""
    texto = (texto or "").strip()
    return bool(texto) and len(so_digitos(texto)) == 11 and bool(
        re.fullmatch(r"[0-9.\-\s/]+", texto))


def _parado_48h(momento, agora):
    """FR13b: parado há mais de 48 horas (badge em destaque e aviso do Meu dia)."""
    from datetime import timedelta
    return bool(momento and agora and (agora - momento) > timedelta(hours=48))


def ha_quanto(desde, agora):
    """ "há 25 min", "há 5 h", "há 1 dia", "há 3 dias"; vazio sem data."""
    if not desde:
        return ""
    minutos = max(int((agora - desde).total_seconds() // 60), 0)
    if minutos < 60:
        return "há %d min" % max(minutos, 1)
    if minutos < 48 * 60:
        return "há %d h" % (minutos // 60)
    dias = minutos // 1440
    return "há %d dia" % dias if dias == 1 else "há %d dias" % dias


#: FW2: o selo da conferência quando o código chegou só por e-mail
SELO_CELULAR = "Celular não confirmado (código chegou só por e-mail)"


def celular_formatado(numero):
    """FR6 (dono, 24/10: "o celular e o CPF nunca podem ficar mascarados" na área): "(48) 99123-4567"
    (sem o 55); número fora do formato: os dígitos como vieram; vazio: ""."""
    digitos = so_digitos(numero)
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    if len(digitos) == 11:
        return "(%s) %s-%s" % (digitos[:2], digitos[2:7], digitos[7:])
    if len(digitos) == 10:
        return "(%s) %s-%s" % (digitos[:2], digitos[2:6], digitos[6:])
    return digitos


def aviso_codigo_inteiro(texto, destinos):
    """V5 (dono, 10/11 — D-V8, "nada mascarado" nas telas da equipe): o "Último código" com o celular
    e o e-mail INTEIROS. Desde 27/10 o `gz_sign` já grava o aviso da equipe inteiro
    (`codigo_aviso_equipe`); o gravado antes ("****3903", "a•••@gmail.com") é desmascarado aqui, na
    hora de mostrar, só com os destinos que RECEBERAM aquele código (`codigo_destinos`,
    "<dígitos>|<e-mail>": o celular só se os 4 finais batem; o e-mail só se a inicial e o domínio
    batem). O texto gravado não muda."""
    texto = texto or ""
    if not texto or not destinos:
        return texto
    fone, _sep, email = str(destinos).partition("|")
    digitos = so_digitos(fone)
    if len(digitos) >= 8:
        texto = texto.replace("****%s" % digitos[-4:], gz_sign_fone_legivel(digitos))
    email = (email or "").strip()
    if "@" in email:
        local, dominio = email.rsplit("@", 1)
        texto = re.sub(re.escape(local[:1]) + r"(?:•••|\*\*\*)@" + re.escape(dominio) + r"\b",
                       lambda _m: email, texto, flags=re.IGNORECASE)
    return texto


def idade_em(nascimento, hoje):
    if not nascimento:
        return None
    return relativedelta(hoje, nascimento).years


def pagina_pedida(p):
    try:
        pagina = int(p or 1)
    except (TypeError, ValueError, OverflowError):
        return 1
    return min(max(pagina, 1), PAGINA_MAXIMA)


class GzRecepcaoConsulta(models.AbstractModel):
    _name = "gz.recepcao.consulta"
    _description = "Gestão de Contratos: leituras da área (só pelo servidor)"

    # ── domínios das abas ───────────────────────────────────────────────
    @api.model
    def _gz_dom_termo_pendente(self):
        """Há termo a assinar (o principal ou um complementar), recusado ou vencido."""
        a_assinar = [("estado", "not in", TERMO_FORA + ("assinado",))]
        return Domain.OR([Domain("termo_alerta", "in", ("recusado", "vencido")),
                          Domain("estado", "=", "aguardando_assinatura"),
                          Domain("contrato_id", "any", a_assinar),
                          Domain("termo_ids", "any", a_assinar)])

    @api.model
    def _gz_dom_ja_assinou(self):
        return Domain("contrato_id.estado", "=", "assinado") \
            | Domain("termo_ids", "any", [("estado", "=", "assinado")])

    @api.model
    def _gz_dom_falta_documento(self):
        return Domain("estado", "=", "pendente") \
            & self.env["gz.clinica.adesao"]._gz_crm_dominio_falta_documento() \
            & ~self._gz_dom_termo_pendente()

    @api.model
    def _gz_dominio_aba(self, unidade, aba, filtro="todos", agora=None):
        Adesao = self.env["gz.clinica.adesao"]
        unidade_d = Domain("company_id", "=", unidade.id)
        if aba == "conferir":
            # FR15 (dono, 26/10): TUDO o que já foi assinado e não foi aprovado — com ou sem as
            # fotos. Fica de fora o que ainda tem termo a assinar (está no "Esperando") e o
            # DEVOLVIDO ao associado para corrigir (R3: espera ele assinar de novo).
            dominio = unidade_d & Domain("estado", "=", "pendente") \
                & ~self._gz_dom_termo_pendente() & Domain("gz_rc_devolvido_em", "=", False)
            if filtro == "vencidos":
                dominio &= self._gz_dom_vencido(agora)
            elif filtro == "fotos":
                dominio &= self._gz_dom_faltam_fotos()
            elif filtro == "prontos":
                dominio &= ~self._gz_dom_faltam_fotos()
            return dominio
        if aba == "esperando":
            # FR8: o atrasado (parado há mais que o prazo da unidade) vai para "Ligar"; com a
            # ligação de hoje registrada, volta a aparecer aqui até amanhã (nunca some das abas).
            # FR9: o que espera o termo em papel não tem telefone para ligar: fica no "Esperando".
            papel = Adesao._gz_rc_dominio_aguarda_papel()
            # FR15: some daqui só o que de fato está no "Ligar" (a base de antes, atrasada)
            return self._gz_dom_esperando(unidade, filtro) \
                & ~(self._gz_dom_ligar_base(unidade) & self._gz_dom_atrasado(unidade, agora)
                    & self._gz_dom_ligar_hoje(unidade) & ~papel
                    & ~self._gz_dom_numero_bloqueado(unidade, agora))
        if aba == "ligar":
            falha = Domain("aviso_falhou", "=", True) \
                & Domain("estado", "not in", ("concluida", "cancelada"))
            # FR15: o "Ligar" continua igual (dono): os atrasados de quem deve algo ao associado
            atrasados = self._gz_dom_ligar_base(unidade) & self._gz_dom_atrasado(unidade, agora)
            # V7 (dono, 10/11 10:29): o "Para conferir" com o prazo VENCIDO também entra no "Ligar"
            # (a recepção toma uma posição ativa); continua no "Para conferir" e no "Meu dia"
            conferencia = self._gz_dom_ligar_conferencia(unidade, agora)
            return unidade_d & self._gz_dom_ligar_hoje(unidade) & (falha | atrasados | conferencia) \
                & ~Adesao._gz_rc_dominio_aguarda_papel() \
                & ~self._gz_dom_numero_bloqueado(unidade, agora)
        if aba == "resolvidos":
            limite = (agora or fields.Datetime.now()) - timedelta(days=RESOLVIDOS_DIAS)
            aprovados = Domain("estado", "=", "concluida") & Domain("concluida_em", ">=", limite)
            encerrados = Domain("estado", "=", "cancelada") \
                & Domain("primeiro_envio_em", "!=", False) & Domain("write_date", ">=", limite)
            # obra 0811 (L2): os chips "Aprovados" e "Encerrados"
            partes = {"aprovados": aprovados, "encerrados": encerrados}
            return unidade_d & partes.get(filtro, aprovados | encerrados)
        return Domain.FALSE

    @api.model
    def _gz_dom_ligar_conferencia(self, unidade, agora=None):
        """V7 (dono, 10/11): o "Para conferir" com o prazo de conferência VENCIDO — também vai ao
        "Ligar" (sem sair do "Para conferir" nem do "Meu dia")."""
        return self._gz_dominio_aba(unidade, "conferir", "vencidos", agora=agora)

    @api.model
    def _gz_dom_numero_bloqueado(self, unidade, agora=None):
        """Obra 0811 (item 13, R-SEG): os pedidos que estariam no "Ligar" com o número marcado como
        errado (`_gz_numero_bloqueado`, deste pedido ou de outro da mesma pessoa) — ligar para ele
        não adianta; o pedido volta ao "Esperando" com o "Número errado" e o "Atualizar contato".
        O bloqueio é calculado (a chave do destino de agora), então a conta é por pedido, só nos
        candidatos do "Ligar" (poucos)."""
        Adesao = self.env["gz.clinica.adesao"]
        falha = Domain("aviso_falhou", "=", True) \
            & Domain("estado", "not in", ("concluida", "cancelada"))
        candidatos = Adesao.search(
            Domain("company_id", "=", unidade.id)
            & (falha | (self._gz_dom_ligar_base(unidade) & self._gz_dom_atrasado(unidade, agora))
               | self._gz_dom_ligar_conferencia(unidade, agora))
            & (Domain("numero_errado_chave", "!=", False)
               | Domain("titular_id.gz_adesao_numeros_errados", "!=", False)))
        bloqueados = candidatos.filtered(lambda pedido: pedido._gz_numero_bloqueado())
        return Domain("id", "in", bloqueados.ids) if bloqueados else Domain.FALSE

    @api.model
    def _gz_dom_faltam_fotos(self):
        """O assinado que ainda deve fotos (as exigidas ou as que a equipe pediu de novo)."""
        return self.env["gz.clinica.adesao"]._gz_crm_dominio_falta_documento()

    @api.model
    def _gz_dom_da_area(self):
        """FR15: o pedido que é da RECEPÇÃO (o que ela preencheu, corrigiu, editou, devolveu, mandou
        para o papel, ou que já tinha assinatura). O pedido do SITE que a pessoa largou sem assinar
        fica com o CRM ("Contratos parados"), como antes — não inunda a lista da recepção."""
        return Domain.OR([Domain("gz_rc_preenchido", "=", True), Domain("gz_rc_aditivo", "=", True),
                          Domain("gz_rc_exclusao", "=", True),
                          Domain("gz_rc_devolvido_em", "!=", False),
                          Domain("assinatura_papel", "=", True),
                          Domain("gz_rc_correcao_ids", "!=", False), self._gz_dom_ja_assinou(),
                          # 2611a (OD-04): o termo que NÃO saiu (envio falhou) é falha do sistema,
                          # não abandono: vai ao "Esperando", com o aviso e o Reenviar (termo novo)
                          Domain("termo_ids", "any", [("estado", "in", ("rascunho", "gerado")),
                                                      ("envio_erro", "!=", False)]),
                          Domain("contrato_id", "any", [("estado", "in", ("rascunho", "gerado")),
                                                        ("envio_erro", "!=", False)])])

    @api.model
    def _gz_dom_esperando(self, unidade, filtro="todos"):
        """FR15 (dono, 26/10): o "Esperando o associado" = TUDO o que a recepção preencheu (ou
        mexeu) e ainda NÃO foi assinado. Nada assinado aparece aqui: o assinado (com ou sem fotos)
        está no "Para conferir"."""
        unidade_d = Domain("company_id", "=", unidade.id)
        Adesao = self.env["gz.clinica.adesao"]
        base = unidade_d & Domain("estado", "in", ESTADOS_ABERTOS) \
            & (self._gz_dom_termo_pendente() | Domain("gz_rc_devolvido_em", "!=", False)) \
            & self._gz_dom_da_area()
        papel = Adesao._gz_rc_dominio_aguarda_papel()
        reassinatura = Domain.OR([self._gz_dom_ja_assinou(), Domain("gz_rc_devolvido_em", "!=", False),
                                  Domain("gz_rc_aditivo", "=", True),
                                  Domain("gz_rc_exclusao", "=", True),
                                  Domain("gz_rc_correcao_ids", "!=", False)])
        partes = {"papel": papel, "reassinatura": ~papel & reassinatura,
                  "celular": ~papel & ~reassinatura}
        if filtro in partes:
            return base & partes[filtro]
        return base

    @api.model
    def _gz_dom_ligar_base(self, unidade, filtro="todos"):
        """O "Esperando" de ANTES da FR15 (quem JÁ assinou e deve algo): a base da aba "Ligar", que
        o dono manteve igual."""
        unidade_d = Domain("company_id", "=", unidade.id)
        Adesao = self.env["gz.clinica.adesao"]
        documentos = self._gz_dom_falta_documento()
        partes = {
            "documentos": documentos & Domain("docs_escolha", "!=", "recepcao"),
            "recepcao": documentos & Domain("docs_escolha", "=", "recepcao"),
            "reassinatura": Domain("estado", "in", ESTADOS_ABERTOS) & Domain.OR([
                self._gz_dom_termo_pendente() & self._gz_dom_ja_assinou(),
                # R3: devolvido para o associado corrigir; o aditivo do "Editar contrato"
                Domain("gz_rc_devolvido_em", "!=", False),
                (Domain("gz_rc_aditivo", "=", True) | Domain("gz_rc_exclusao", "=", True))
                & self._gz_dom_termo_pendente()]),
            # FR9: "Aguardando termo assinado em papel" (o caminho offline)
            "papel": Adesao._gz_rc_dominio_aguarda_papel(),
        }
        if filtro in partes:
            return unidade_d & partes[filtro]
        return unidade_d & Domain.OR(list(partes.values()))

    ORDEM_ABA = {
        "conferir": "atrasada desc, prazo_em asc nulls last, enviada_em asc, id asc",
        "esperando": "enviada_em asc nulls first, id asc",
        "ligar": "id asc",
        "resolvidos": "write_date desc, id desc",
    }

    # ── a lista ─────────────────────────────────────────────────────────
    @api.model
    def _gz_contadores(self, unidade):
        Adesao = self.env["gz.clinica.adesao"]
        agora = fields.Datetime.now()
        return {aba: Adesao.search_count(self._gz_dominio_aba(unidade, aba, agora=agora))
                for aba in ABAS}

    @api.model
    def _gz_lista(self, unidade, aba, filtro="todos", pagina=1, novo_desde=None):
        """{"linhas", "pagina", "tem_mais", "anterior", "total"} da aba."""
        aba = aba if aba in ABAS else "conferir"
        filtro = filtro if filtro in dict(FILTROS_ABA.get(aba, ())) else "todos"
        Adesao = self.env["gz.clinica.adesao"]
        agora = fields.Datetime.now()
        dominio = self._gz_dominio_aba(unidade, aba, filtro, agora=agora)
        total = Adesao.search_count(dominio)
        ultima = max(-(-total // POR_PAGINA), 1)
        pagina = min(pagina_pedida(pagina), ultima)
        pedidos = Adesao.search(dominio, order=self.ORDEM_ABA[aba],
                                offset=(pagina - 1) * POR_PAGINA, limit=POR_PAGINA)
        montar = {"conferir": self._gz_linha_conferir, "esperando": self._gz_linha_esperando,
                  "ligar": self._gz_linha_ligar, "resolvidos": self._gz_linha_resolvidos}[aba]
        linhas = [montar(pedido, agora, novo_desde) for pedido in pedidos]
        return {"linhas": linhas, "pagina": pagina, "tem_mais": pagina < ultima,
                "anterior": pagina > 1, "total": total, "aba": aba, "filtro": filtro}

    @api.model
    def _gz_nome(self, pedido):
        return nome_seguro(pedido.t_nome or pedido.titular_id.name or "") or pedido.name

    @api.model
    def _gz_tipo(self, pedido):
        if pedido.gz_rc_aditivo or pedido.gz_rc_exclusao:
            partes = (["Aditivo ao contrato"] if pedido.gz_rc_aditivo else []) \
                + (["exclusão de dependente"] if pedido.gz_rc_exclusao else []) \
                + ([] if pedido._gz_rc_so_aditivo() else ["inclusão"])
            texto = " e ".join(partes) if len(partes) < 3 else "%s, %s e %s" % tuple(partes)
            return texto[:1].upper() + texto[1:]
        return "Contrato novo" if pedido.tipo == "cadastro" else "Inclusão de dependente"

    @api.model
    def _gz_quantos_dependentes(self, pedido):
        quantos = len(pedido.dependente_ids.filtered(lambda l: l.situacao != "removido"))
        if not quantos:
            return "Só titular"
        return "1 dependente" if quantos == 1 else "%d dependentes" % quantos

    @api.model
    def _gz_alertas(self, pedido, sem_fotos=False):
        """Os avisos da conferência, calculados pelo ESTADO ATUAL do pedido (auditoria funcional do
        pr1, R-2): o texto livre `alertas` que o autoatendimento grava só acumula (o "a pessoa vai
        enviar depois" ficava com as fotos já recebidas) e NÃO é lido aqui. Cada aviso some quando
        a situação dele some. Dados pessoais inteiros (tela interna; só links saem — `texto_seguro`).

        `sem_fotos`: sem os avisos de foto ("Faltam documentos", "Documento pedido de novo") —
        quem chama já mostra o "Falta: …" do FR15 (`_gz_faltam_fotos_texto`), que diz o mesmo."""
        registro = pedido.sudo()
        alertas = []

        def avisar(texto):
            texto = texto_seguro(texto, ALERTA_MAX, dados=False)
            if texto and texto not in alertas:
                alertas.append(texto)

        rotulos = dict(registro.FOTOS)
        cadastro = registro.tipo == "cadastro"
        if cadastro:
            faltam = [rotulos[campo] for campo in registro._gz_fotos_faltando()]
            if faltam and not sem_fotos:
                avisar("Faltam documentos: %s" % ", ".join(faltam))
            pedidos = [rotulos[campo] for campo in registro._gz_docs_pedidos_lista()
                       if campo in rotulos and rotulos[campo] not in faltam]
            if pedidos and not sem_fotos:
                avisar("Documento pedido de novo, ainda não recebido: %s" % ", ".join(pedidos))
            if registro.t_sem_email_motivo:
                avisar("Sem e-mail: %s" % registro.t_sem_email_motivo.rstrip("."))
            self._gz_alertas_do_cadastro_existente(registro, avisar)
            self._gz_alertas_da_uc(registro, avisar)
        if registro.termo_alerta == "recusado":
            avisar("O titular recusou o termo")
        elif registro.termo_alerta == "vencido":
            avisar("O prazo para assinar o termo venceu")
        if registro._gz_troca_a_confirmar():
            avisar("Troca de celular a confirmar: confira o documento do titular e confirme "
                   "abaixo")
        # 2611a (OD-03/OD-04): o que antes só aparecia na recusa do Aprovar
        if cadastro and registro.gz_titular_divergente:
            avisar("Nome diferente do cadastro: %s Se for a mesma pessoa (o nome mudou), marque "
                   "\"É a mesma pessoa\" na conferência" % registro.gz_titular_divergente)
        for termo in registro._gz_termos_que_nao_sairam():
            avisar("Termo não gerado: %s. Corrija o dado e use \"Reenviar o link\" (sai um termo "
                   "novo)" % (termo.envio_erro or "").strip().rstrip("."))
        for linha in registro.dependente_ids.filtered(lambda l: l.situacao == "conferencia"):
            avisar("Conferir na recepção: %s (%s)" % (
                linha.nome or "", (linha.motivo or "a conferir").strip().rstrip(".")))
        for linha in registro.dependente_ids.filtered(
                lambda l: l.situacao == "aguardando" and not so_digitos(l.cpf)
                and l.data_nascimento):
            parecidos = linha._gz_parecidos()
            if parecidos:
                avisar("Possível duplicidade: %s já aparece %s" % (linha.nome or "", parecidos[0]))
        return alertas

    @api.model
    def _gz_alertas_do_cadastro_existente(self, registro, avisar):
        """O CPF do pré-cadastro que já tem cadastro: titular ativo em outro convênio, já foi
        titular (readesão) ou paciente sem convênio — pela situação de AGORA dos vínculos."""
        cadastro = registro.cadastro_existente_id
        if not cadastro:
            return
        vinculos = self.env["gz.clinica.paciente.convenio"].search([
            ("paciente_id", "=", cadastro.id), ("tipo_titularidade", "=", "titular")])
        ativos = vinculos.filtered("ativo") - registro.titular_vinculo_id
        if ativos:
            avisar("Já é titular ativo em outro convênio (%s)"
                   % ", ".join(ativos.mapped("convenio_id.name")))
        elif vinculos - registro.titular_vinculo_id:
            avisar("Já foi titular e saiu: está voltando a ser associado — conferir as regras da volta")
        else:
            avisar("Já é paciente da clínica: na aprovação, o pré-cadastro usa o cadastro "
                   "existente")

    @api.model
    def _gz_alertas_da_uc(self, registro, avisar):
        uc = so_digitos(registro.t_uc)
        if not uc or not registro.convenio_id:
            return
        outros = self.env["gz.clinica.paciente.convenio"].search([
            ("convenio_id", "=", registro.convenio_id.id), ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True), ("numero_identificacao", "in", list({uc, registro.t_uc})),
            ("paciente_id", "not in", (registro.titular_id | registro.cadastro_existente_id).ids)],
            limit=1)
        if outros:
            # O1 (obra 0811, R-SEG): sem a UC no texto (o aviso vai à ficha E à lista)
            avisar("A UC informada já é usada por outro titular deste convênio")

    def _gz_linha_conferir(self, pedido, agora, novo_desde):
        vencido = bool(pedido.atrasada or (pedido.prazo_em and pedido.prazo_em <= agora))
        ha = ha_quanto(pedido.enviada_em, agora)
        if vencido:
            prazo = ("%s — prazo vencido" % ha) if ha else "Prazo vencido"
        else:
            quando = pedido._gz_quando_confere(agora)
            prazo = ("%s — conferir %s" % (ha, quando)) if ha else "Conferir %s" % quando
        faltam = self._gz_faltam_fotos_texto(pedido)
        # o "Falta: …" já diz quais fotos: o aviso antigo de fotos sairia duplicado
        alertas = self._gz_alertas(pedido, sem_fotos=bool(faltam))
        return {
            "id": pedido.id, "numero": pedido.name or "", "nome": self._gz_nome(pedido),
            "tipo": self._gz_tipo(pedido), "deps": self._gz_quantos_dependentes(pedido),
            "novo": bool(novo_desde and pedido.enviada_em and pedido.enviada_em > novo_desde),
            "alertas": alertas[:ETIQUETAS_NA_LISTA], "mais_alertas": max(len(alertas) - ETIQUETAS_NA_LISTA, 0),
            "prazo": prazo, "prazo_cls": "gz-sla-atraso" if vencido else "gz-sla-ok",
            # FR15: "Falta: conta de luz, selfie" (âmbar) ou "Pronto para aprovar" (verde) e,
            # faltando foto, o próximo lembrete automático ao associado (para não cobrar em dobro)
            "faltam": ", ".join(faltam),
            "lembrete": self._gz_proximo_lembrete(pedido, True, agora) if faltam else "",
        }

    @api.model
    def _gz_faltam_fotos_texto(self, pedido):
        """As fotos que o assinado ainda deve (as exigidas que não chegaram e as que a equipe
        pediu de novo), em palavras — ou [] (pronto para aprovar)."""
        registro = pedido.sudo().with_context(bin_size=True)
        if registro.tipo != "cadastro":
            return []
        rotulos = dict(registro.FOTOS)
        faltam = [rotulos[campo] for campo in registro._gz_fotos_faltando() if campo in rotulos]
        pedidas = [rotulos[campo] for campo in registro._gz_docs_pedidos_lista()
                   if campo in rotulos and rotulos[campo] not in faltam] \
            if registro.documentos_pendentes else []
        if registro.documentos_pendentes and not faltam and not pedidas:
            # o MESMO critério do filtro "Faltam fotos" (o documento pedido de novo pela equipe)
            pedidas = ["documento pedido pela equipe"]
        return faltam + pedidas

    @api.model
    def _gz_situacao_esperando(self, pedido):
        """(rótulo do filtro, o que falta) de um pedido do "Esperando". V6 (conselho V5, L1/UXA-05):
        só o ESTADO, curto, dizendo quem age; o "como resolver" fica no "?" da fila e o detalhe da
        devolução, no Andamento e no Histórico e notas (dono, 10/11: aviso que repete o histórico sai)."""
        if pedido.gz_rc_devolvido_em:
            return "Reassinatura", "Devolvido para corrigir e assinar de novo"
        correcao = pedido.gz_rc_correcao_ids[:1]
        if pedido._gz_rc_em_substituicao() and pedido._gz_termos().filtered(
                lambda c: c.estado != "assinado") and not pedido.termo_alerta:
            campos = ", ".join(dict.fromkeys(m.get("rotulo", "").lower() for m in (
                correcao.mudancas or []) if isinstance(m, dict)))
            return "Reassinatura", "Termo corrigido aguardando a nova assinatura%s" % (
                " (%s)" % campos if campos else "")
        if pedido.gz_rc_aditivo and not pedido.termo_alerta:
            return "Reassinatura", "Aditivo ao contrato aguardando a assinatura do titular"
        if pedido.gz_rc_exclusao and not pedido.termo_alerta:
            return "Reassinatura", "Exclusão de dependente aguardando a assinatura do titular"
        situacao = pedido._gz_parado_situacao()
        if situacao in ("aguardando_documentos", "documentos_na_recepcao"):
            rotulos = dict(pedido.FOTOS)
            faltam = [rotulos[campo] for campo in pedido._gz_fotos_faltando()]
            pedidos = [rotulos[campo] for campo in pedido._gz_docs_pedidos_lista()
                       if campo in rotulos and rotulos[campo] not in faltam]
            lista = faltam + pedidos
            if situacao == "documentos_na_recepcao":
                motivo = "Disse que traz os documentos na recepção"
                if lista:
                    motivo += " (%s)" % ", ".join(lista)
                return "Vai trazer na recepção", motivo
            motivo = ("Falta %s" % ", ".join(lista)) if lista else "Documento pedido pela equipe"
            return "Documentos", motivo
        if situacao == "termo_recusado":
            return "Reassinatura", "Recusou o termo"
        if situacao == "termo_vencido":
            return "Reassinatura", "O prazo para assinar venceu"
        if not pedido.filtered_domain(self._gz_dom_ja_assinou()):
            # FR15: o contrato que a recepção preencheu e ainda não foi assinado nenhuma vez
            return "Assinar no celular", "Falta abrir o link e assinar"
        return "Reassinatura", "Termo a assinar de novo (o pedido mudou depois da assinatura)"

    def _gz_linha_esperando(self, pedido, agora, novo_desde):
        if pedido._gz_rc_aguarda_papel():
            # FR9: o selo, o "Anexar termo assinado" e nada de lembrete nem reenvio (sem canal).
            from .termo_papel import SELO_PAPEL
            return {
                "id": pedido.id, "numero": pedido.name or "", "nome": self._gz_nome(pedido),
                "tipo": self._gz_tipo(pedido), "filtro": SELO_PAPEL,
                "motivo": "Imprima o termo, a pessoa assina à mão e anexe a foto ou o PDF",
                "desde": ha_quanto(pedido._gz_parado_movimentacao(), agora),
                "parado48": _parado_48h(pedido._gz_parado_movimentacao(), agora),
                "lembrete": "Sem lembretes: a pessoa não deu celular nem e-mail",
                "capturar": False, "reenviar": False,
                "papel": "/recepcao/contratos/contrato/%d" % pedido.id,
            }
        filtro, motivo = self._gz_situacao_esperando(pedido)
        documentos = filtro in ("Documentos", "Vai trazer na recepção")
        return {
            "id": pedido.id, "numero": pedido.name or "", "nome": self._gz_nome(pedido),
            "tipo": self._gz_tipo(pedido), "filtro": filtro, "motivo": texto_seguro(motivo, 300, dados=False),
            "desde": ha_quanto(pedido._gz_parado_movimentacao(), agora),
                "parado48": _parado_48h(pedido._gz_parado_movimentacao(), agora),
            "lembrete": self._gz_proximo_lembrete(pedido, documentos, agora),
            "capturar": documentos and pedido.tipo == "cadastro"
            and bool(pedido._gz_fotos_faltando() or pedido._gz_docs_pedidos_lista()),
            "reenviar": True,
            # FR15 (dono): ainda não assinado → dá para editar (o "Corrigir" de sempre: termo
            # novo, link novo; o antigo deixa de valer)
            "editar": "/recepcao/contratos/pedido/%d/corrigir" % pedido.id
            if self.env["gz.recepcao.acao"]._gz_pode_corrigir(pedido)[0] else "",
        }

    @api.model
    def _gz_proximo_lembrete(self, pedido, documentos, agora):
        """ "Próximo lembrete automático: amanhã às 9h (2º de 3)" — pela MESMA conta da rotina (H5,
        `_gz_lembrete_previsto`), sem gravar; ou por que não há lembrete."""
        if pedido.gz_wa_retida:
            # FW1: o modo restrito do WhatsApp reteve uma mensagem automática deste pedido.
            return "Mensagem automática não enviada (WhatsApp restrito). Use Reenviar se precisar."
        if modo_restrito(self.env):
            return "Sem lembretes automáticos (WhatsApp restrito)"
        momento = "documentos_faltam" if documentos else "assinar_lembrete"
        quando, motivo = pedido._gz_lembrete_previsto(momento, agora)
        if not quando:
            return {
                "desligado": "Sem lembretes automáticos nesta unidade",
                "sem_termo": "Sem lembrete automático",
                "sem_documentos": "Sem lembretes automáticos (escolheu levar na recepção)"
                if pedido.docs_escolha == "recepcao" else "Sem lembrete automático agora",
                "maximo": "Os lembretes automáticos já foram todos enviados",
            }.get(motivo, "Sem lembrete automático agora")
        empresa = pedido._gz_empresa()
        contador, maximo = (("docs_lembretes", empresa.gz_adesao_docs_lembretes_max)
                            if documentos else
                            ("assinatura_lembretes", empresa.gz_adesao_lembretes_assinatura_max))
        ordem = " (%dº de %d)" % (pedido[contador] + 1, maximo) if maximo else ""
        if quando <= agora:
            return "Próximo lembrete automático: na próxima rodada das mensagens%s" % ordem
        local = pytz.utc.localize(quando).astimezone(empresa._gz_fuso())
        hoje = empresa._gz_hoje()
        hora = local.strftime("%Hh") if local.minute == 0 else local.strftime("%Hh%M")
        if local.date() == hoje:
            dia = "hoje"
        elif local.date() == hoje + timedelta(days=1):
            dia = "amanhã"
        else:
            dia = local.strftime("%d/%m")
        return "Próximo lembrete automático: %s às %s%s" % (dia, hora, ordem)

    def _gz_linha_ligar(self, pedido, agora, novo_desde):
        linha = self._gz_linha_ligar_falha(pedido, agora, novo_desde)
        # FR8: o atrasado do "Esperando" (pode também ter mensagem não entregue)
        dias = self._gz_atrasado_dias(pedido.company_id, pedido, agora)
        if dias:
            _filtro, falta = self._gz_situacao_esperando(pedido)
            atraso = "Atrasado há %d dia%s · %s" % (dias, "" if dias == 1 else "s", falta)
            linha["motivo"] = texto_seguro(atraso, 300, dados=False) + (
                " · %s" % linha["motivo"] if pedido.aviso_falhou else "")
            if not pedido.aviso_falhou:
                linha["quando"] = ""
        elif pedido.filtered_domain(self._gz_dom_ligar_conferencia(pedido.company_id, agora)):
            # V7: a conferência vencida (o pedido continua no "Para conferir")
            prazo = pedido.prazo_em
            vencido = max((agora - prazo).days, 0) if prazo and prazo <= agora else 0
            ha = ("há %d dia%s" % (vencido, "" if vencido == 1 else "s")) if vencido else "hoje"
            falta = "faltam fotos" if pedido.filtered_domain(self._gz_dom_faltam_fotos()) \
                else "pronto para conferir"
            texto = "Conferência vencida %s · %s" % (ha, falta)
            linha["motivo"] = texto + (" · %s" % linha["motivo"] if pedido.aviso_falhou else "")
            if not pedido.aviso_falhou:
                linha["quando"] = ""
            linha["conferencia"] = True
        linha["atrasado"] = bool(dias)
        return linha

    def _gz_linha_ligar_falha(self, pedido, agora, novo_desde):
        falhou = pedido.envio_ids.filtered(
            lambda envio: envio.estado == "falhou" and envio.destinatario == "solicitante"
        ).sorted("id", reverse=True)[:1]
        rotulo = MOMENTOS.get(falhou.momento, {}).get("rotulo") if falhou else ""
        numero = pedido._gz_destino_whatsapp() or ""
        return {
            "id": pedido.id, "numero": pedido.name or "", "nome": self._gz_nome(pedido),
            "motivo": "Não chegou: %s" % rotulo.lower() if rotulo else "Uma mensagem não chegou",
            "quando": ("Não entregue em %s" % pedido._gz_hora_local(falhou.write_date,
                                                                    "%d/%m às %H:%M"))
            if falhou else "",
            "celular": celular_formatado(numero),
            "tentativas": self._gz_tentativas(pedido),
        }

    @api.model
    def _gz_tentativas(self, pedido):
        """ "Nenhuma tentativa ainda" / "1 tentativa: não atendeu (21/10 às 16:20)" — do registro
        da área (ato "ligou", de qualquer recepcionista da unidade)."""
        Log = self.env["gz.recepcao.log"].sudo()
        dominio = [("pedido_id", "=", pedido.id), ("ato", "=", "ligou")]
        quantas = Log.search_count(dominio)
        if not quantas:
            return "Nenhuma tentativa ainda"
        ultima = Log.search(dominio, order="data desc, id desc", limit=1)
        # FR8: o detalhe é "resultado" (antigo) ou "contexto:resultado[:motivo]"
        partes = (ultima.campo or "").split(":")
        resultado = partes[1] if len(partes) > 1 else partes[0]
        rotulo = ROTULOS_TENTATIVA.get(resultado, "registrada")
        return "%d tentativa%s: %s (%s)" % (
            quantas, "" if quantas == 1 else "s", rotulo.lower(),
            pedido._gz_hora_local(ultima.data, "%d/%m às %H:%M"))

    @api.model
    def _gz_quem_resolveu(self, pedido):
        """(nome, quando) da última mudança do campo "estado" (o rastreio do chatter)."""
        campo = self.env["ir.model.fields"]._get("gz.clinica.adesao", "estado")
        rastreio = self.env["mail.tracking.value"].search(
            [("field_id", "=", campo.id), ("mail_message_id.model", "=", "gz.clinica.adesao"),
             ("mail_message_id.res_id", "=", pedido.id)], order="id desc", limit=1)
        mensagem = rastreio.mail_message_id
        autor = mensagem.author_id
        raiz = self.env.ref("base.partner_root")
        nome = "" if not autor or autor == raiz else primeiro_nome_seguro(autor.name)
        return nome, (mensagem.date if mensagem else pedido.concluida_em or pedido.write_date)

    @api.model
    def _gz_saida_desfeita(self, pedido):
        """A exclusão assinada (o "Editar contrato") que o gestor DESFEZ depois ("Desfazer a
        saída", o evento `exclusao_anulada` do núcleo, com `evento_anulado_id` = a saída).

        A ligação pedido → saída: o evento de saída não aponta o termo nem o pedido (nenhum campo
        liga os dois), então ela vem do TERMO ASSINADO — as pessoas do termo
        (`dependente_vinculo_ids`) e, de cada uma, a PRIMEIRA saída (`exclusao`) do vínculo
        gravada depois que o termo nasceu: o vínculo estava ativo quando o termo nasceu (só sai
        quem está ativo) e a saída que o termo grava na assinatura é a primeira dele dali em
        diante. Devolve {} (nada desfeito) ou {"desfeitas", "pessoas", "quando", "texto"}."""
        registro = pedido.sudo()
        termos = registro._gz_rc_exclusoes().filtered(lambda c: c.estado == "assinado")
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        pessoas, desfeitas, ultima = 0, 0, False
        for termo in termos:
            for vinculo in termo.dependente_vinculo_ids:
                pessoas += 1
                saida = Evento.search([
                    ("vinculo_id", "=", vinculo.id), ("tipo", "=", "exclusao"),
                    ("data", ">=", termo.create_date)], order="data, id", limit=1)
                anulacao = saida.anulacao_ids.sorted(lambda e: (e.data, e.id))[-1:] \
                    if saida else Evento
                if anulacao:
                    desfeitas += 1
                    ultima = max(ultima, anulacao.data) if ultima else anulacao.data
        if not desfeitas:
            return {}
        texto = "saída desfeita em %s" % registro._gz_hora_local(ultima, "%d/%m")
        if desfeitas < pessoas:
            texto = "%s (%d de %d pessoas)" % (texto, desfeitas, pessoas)
        return {"desfeitas": desfeitas, "pessoas": pessoas, "quando": ultima, "texto": texto}

    def _gz_linha_resolvidos(self, pedido, agora, novo_desde):
        nome, quando = self._gz_quem_resolveu(pedido)
        hora = pedido._gz_hora_local(quando, "%d/%m às %H:%M")
        if pedido.estado == "concluida":
            texto = "Aprovado por %s — %s" % (nome, hora) if nome else "Aprovado — %s" % hora
        else:
            motivo = texto_seguro(pedido.motivo_pendencia or "", 160, dados=False)
            texto = "Não aprovado%s%s — %s" % (
                (" por %s" % nome) if nome else "", (": %s" % motivo) if motivo else "", hora)
        if pedido.estado == "cancelada" and pedido.gz_rc_suspeita_em:
            texto = "Bloqueado (\"não fui eu\")%s — gestor avisado — %s" % (
                (" por %s" % nome) if nome else "", hora)
        desfeita = {}
        if pedido.estado == "concluida" and pedido._gz_rc_do_editar() \
                and pedido._gz_rc_so_aditivo():
            assinados = pedido._gz_rc_termos_editar().filtered(lambda c: c.estado == "assinado")
            if assinados.filtered(lambda c: c.efeito_estado == "falhou"):
                texto = "Assinado pelo titular — efeito pendente com o gestor — %s" % hora
            elif pedido.gz_rc_aditivo:
                texto = "Aditivo assinado pelo titular — %s" % hora
            else:
                # obra 0512 (B2): a saída que o gestor desfez depois não fica como feita
                desfeita = self._gz_saida_desfeita(pedido)
                texto = "Exclusão assinada pelo titular — %s" % (
                    desfeita["texto"] if desfeita else hora)
        pdf = pedido.estado == "concluida" and bool(self._gz_termo_assinado(pedido))
        # OP (25/11): o "Editar contrato" leva à ficha da família ("O que a pessoa quer fazer?")
        editar = self.env["gz.recepcao.editar"]._gz_url_porta(pedido.titular_vinculo_id,
                                                              pedido.company_id) if pdf else ""
        # 27/10/2026 (dono): abaixo do nome, o CPF, a UC do titular e o celular (com o WhatsApp
        # sem texto pronto) — inteiros, como no resto da área (FR6)
        registro = pedido.sudo()
        titular = registro.titular_id
        cadastro = registro.tipo == "cadastro"
        numero_wa, _motivo = registro._gz_parado_numero()
        return {"id": pedido.id, "numero": pedido.name or "", "nome": self._gz_nome(pedido),
                "tipo": self._gz_tipo(pedido), "res": texto, "pdf": pdf, "editar": editar,
                "cpf": cpf_formatado(registro.cpf or titular.vat),
                "uc": (registro.t_uc if cadastro else registro.titular_vinculo_id.numero_identificacao)
                or "",
                "celular": celular_formatado(registro.celular or titular.phone),
                "whatsapp": bool(numero_wa), "saida_desfeita": desfeita}

    @api.model
    def _gz_codigo_bloqueio(self, pedido):
        """{"codigo_bloqueado": bool, "codigo_libera": "dd/mm às HH:MM" ou ""} do pedido aberto."""
        registro = pedido.sudo()
        if registro.estado not in ("aguardando_assinatura", "pendente"):
            return {"codigo_bloqueado": False, "codigo_libera": ""}
        bloqueado, quando = registro._gz_codigo_bloqueado()
        return {"codigo_bloqueado": bloqueado,
                "codigo_libera": registro._gz_hora_local(quando, "%d/%m às %H:%M")
                if bloqueado and quando else ""}

    @api.model
    def _gz_termo_assinado(self, pedido):
        """O termo ASSINADO mais recente do pedido, com o PDF final (a 2ª via), ou vazio. FR9: o
        assinado em papel vale com o papel anexado."""
        return pedido._gz_termos_todos().filtered(
            lambda termo: termo.estado == "assinado" and bool(termo._gz_documento_final())
        ).sorted(lambda termo: (termo.data_assinatura or fields.Datetime.now(), termo.id))[-1:]

    @api.model
    def _gz_convenios(self, unidade):
        """Os convênios DESTA unidade ("Unidade que atende" = ela): os do relatório e do Contrato de
        Dependentes. O convênio sem unidade não entra (seria de todas: o pedido e o relatório
        são sempre de uma unidade só)."""
        return self.env["res.partner"].search(
            [("is_convenio", "=", True), ("convenio_company_id", "=", unidade.id)],
            order="name, id")

    # ── BUSCAR ──────────────────────────────────────────────────────────
    @api.model
    def _gz_buscar(self, unidade, texto):
        """{"tipo": "nome"|"cpf"|"uc"|"curto", "resultados": [...], "mais": bool}."""
        texto = _ESPACOS.sub(" ", (texto or "").strip())[:BUSCA_TEXTO_MAX]
        letras = sum(1 for letra in texto if letra.isalpha())
        digitos = so_digitos(texto)
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        Adesao = self.env["gz.clinica.adesao"]
        do_convenio = Domain("convenio_id.convenio_company_id", "in", [unidade.id, False])
        pedidos_d = Domain("company_id", "=", unidade.id) & Domain("estado", "in", ESTADOS_ABERTOS)
        if letras >= 3:
            tipo = "nome"
            vinculo_d = Domain("paciente_id.name", "ilike", texto)
            pedido_d = Domain("t_nome", "ilike", texto) | Domain("titular_id.name", "ilike", texto)
        elif cpf_completo(texto) and cpf_valido(digitos):
            tipo = "cpf"
            formas = [digitos, "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9],
                                                 digitos[9:])]
            vinculo_d = Domain("paciente_id.vat", "in", formas) \
                | Domain("numero_identificacao", "in", formas)
            pedido_d = Domain("cpf", "=", digitos) | Domain("t_uc", "in", formas)
        elif letras == 0 and len(digitos) >= 4:
            tipo = "uc"
            formas = list({texto, digitos})
            vinculo_d = Domain("numero_identificacao", "in", formas)
            pedido_d = Domain("t_uc", "in", formas) \
                | Domain("titular_vinculo_id.numero_identificacao", "in", formas)
        else:
            return {"tipo": "curto", "resultados": [], "mais": False}
        vinculos = Vinculo.search(do_convenio & vinculo_d, order="ativo desc, id desc",
                                  limit=BUSCA_MAX + 1)
        pedidos = Adesao.search(pedidos_d & pedido_d, order="id desc", limit=BUSCA_MAX + 1)
        mais = len(vinculos) > BUSCA_MAX or len(pedidos) > BUSCA_MAX
        resultados = []
        com_pedido = set()
        abertos = {}
        for pedido in pedidos[:BUSCA_MAX]:
            for parceiro in pedido.titular_id | pedido.dependente_ids.partner_id:
                abertos.setdefault(parceiro.id, pedido)
        for vinculo in vinculos[:BUSCA_MAX]:
            pedido = abertos.get(vinculo.paciente_id.id)
            if pedido:
                com_pedido.add(pedido.id)
            resultados.append(self._gz_resultado_vinculo(vinculo, pedido))
        for pedido in pedidos[:BUSCA_MAX]:
            if pedido.id not in com_pedido:
                resultados.append(self._gz_resultado_pedido(pedido))
        return {"tipo": tipo, "resultados": resultados[:BUSCA_MAX], "mais": mais}

    @api.model
    def _gz_inativo_desde(self, vinculo):
        evento = self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", vinculo.id),
             ("tipo", "in", ("cancelamento", "exclusao", "saida_idade"))],
            order="data desc, id desc", limit=1)
        return evento.data

    @api.model
    def _gz_resultado_vinculo(self, vinculo, pedido):
        paciente = vinculo.paciente_id
        if vinculo.tipo_titularidade == "dependente":
            papel = "dependente de %s" % (primeiro_nome_seguro(vinculo.titular_id.name) or "titular")
        else:
            familia = self.env["gz.clinica.paciente.convenio"].search_count(
                [("titular_id", "=", paciente.id), ("convenio_id", "=", vinculo.convenio_id.id),
                 ("ativo", "=", True), ("tipo_titularidade", "=", "dependente")])
            papel = "titular"
            if vinculo.data_adesao:
                papel += " desde %s" % vinculo.data_adesao.strftime("%m/%Y")
            if familia:
                papel += " · %d dependente%s" % (familia, "" if familia == 1 else "s")
        if vinculo.ativo:
            situacao, classe = "Associado ativo", "gz-sla-ok"
        elif vinculo.aguardando_aprovacao or pedido:
            situacao, classe = "Ainda não pode agendar (em conferência)", "gz-sla-atraso"
        else:
            desde = self._gz_inativo_desde(vinculo)
            situacao = "Inativo desde %s" % desde.strftime("%m/%Y") if desde else "Inativo"
            classe = "gz-sla-atraso"
        # OP (25/11): "Editar contrato" = a ficha da família (também do dependente e do titular
        # cancelado); o pedido em andamento continua com "Abrir pedido". O "Atualizar contato" tem o
        # endereço dele (antes o slot o derivava do endereço do Editar).
        editar = "" if pedido else self.env["gz.recepcao.editar"]._gz_url_porta(
            vinculo, self.env.company)
        contato = "" if pedido else self.env["gz.recepcao.contato"]._gz_url(
            vinculo, self.env.company)
        return {"nome": nome_seguro(paciente.name or ""), "cpf": cpf_formatado(paciente.vat),
                "uc": vinculo.numero_identificacao or "",
                "papel": papel, "situacao": situacao, "classe": classe,
                "pedido_id": pedido.id if pedido else False, "editar": editar,
                "contato": contato}

    @api.model
    def _gz_resultado_pedido(self, pedido):
        return {"nome": self._gz_nome(pedido), "cpf": cpf_formatado(pedido.cpf),
                "uc": pedido.t_uc or pedido.titular_vinculo_id.numero_identificacao or "",
                "papel": "%s · pedido %s" % (self._gz_tipo(pedido).lower(), pedido.name),
                "situacao": "Ainda não pode agendar (pedido em andamento)",
                "classe": "gz-sla-atraso", "pedido_id": pedido.id}

    # ── a ficha do pedido (conferência só leitura) ──────────────────────
    @api.model
    def _gz_itens_checklist(self, pedido):
        """Os itens do checklist deste pedido: os fixos (`CHECKLIST` ou `CHECKLIST_INCLUSAO`).

        Obra 0512 (Q48): o aviso da idade de cada dependente (CLI-8, item a mais no fim) saiu com a
        idade máxima do plano — dependente é qualquer um que o titular inclua, de qualquer idade."""
        return list(CHECKLIST if pedido.tipo == "cadastro" else CHECKLIST_INCLUSAO)

    @api.model
    def _gz_ficha(self, pedido):
        hoje = pedido._gz_empresa()._gz_hoje()
        titular = pedido.titular_id
        cadastro = pedido.tipo == "cadastro"
        nascimento = pedido.t_nascimento if cadastro else titular.data_nascimento
        idade = idade_em(nascimento, hoje)
        if cadastro:
            rua = ", ".join(x for x in (pedido.t_endereco, pedido.t_numero) if x)
            resto = " · ".join(x for x in (pedido.t_complemento, pedido.t_bairro) if x)
            cidade = "/".join(x for x in (pedido.t_cidade, pedido.t_uf) if x)
        else:
            rua, resto = titular.street or "", titular.street2 or ""
            cidade = "/".join(x for x in (titular.city, titular.state_id.code) if x)
        endereco = " — ".join(x for x in (", ".join(x for x in (rua, resto) if x), cidade) if x)
        assinados = pedido._gz_termos().filtered(lambda c: c.estado == "assinado")
        ultima = max(assinados.mapped("data_assinatura"), default=False) if assinados else False
        dependentes = []
        rotulos_parentesco = dict(PARENTESCO)
        situacoes = dict(pedido.dependente_ids._fields["situacao"].selection)
        for linha in pedido.dependente_ids.filtered(lambda l: l.situacao != "removido"):
            anos = idade_em(linha.data_nascimento, hoje)
            dependentes.append({
                "nome": nome_seguro(linha.nome or ""),
                "parentesco": rotulos_parentesco.get(linha.parentesco, ""),
                "idade": ("%d ano%s" % (anos, "" if anos == 1 else "s")) if anos is not None
                else "",
                "cpf": cpf_formatado(linha.cpf) or "não informado",
                "situacao": situacoes.get(linha.situacao, ""),
                "conferir": linha.situacao == "conferencia",
            })
        fotos = []
        tipo_doc = TIPO_DOCUMENTO.get(pedido.tipo_documento)
        for campo in FOTOS_DA_AREA:
            if not pedido[campo]:
                continue
            rotulo = ROTULO_FOTO[campo]
            if campo == "foto_documento" and tipo_doc:
                rotulo = "Documento (%s)" % tipo_doc
            tipo_campo = pedido.TIPO_DO_ARQUIVO.get(campo)
            fotos.append({"campo": campo, "rotulo": rotulo,
                          "pdf": bool(tipo_campo and pedido[tipo_campo] == "pdf"),
                          "url": "/recepcao/contratos/pedido/%d/foto/%s" % (pedido.id, campo)})
        faltam = [dict(pedido.FOTOS)[campo] for campo in pedido._gz_fotos_faltando()] \
            if cadastro else []
        return {
            "id": pedido.id, "numero": pedido.name or "", "tipo": self._gz_tipo(pedido),
            "cadastro": cadastro, "nome": self._gz_nome(pedido),
            "assinado": pedido._gz_hora_local(ultima, "%d/%m/%Y às %H:%M") if ultima else "",
            # FR6 (dono, 24/10): CPF e celular INTEIROS em toda a área (a recepcionista compara
            # com o documento e liga); só o relatório/PDF da cooperativa continua mascarado (F10)
            "cpf": cpf_formatado(pedido.cpf or titular.vat),
            "nascimento": ("%s (%d anos)" % (nascimento.strftime("%d/%m/%Y"), idade))
            if nascimento and idade is not None else "",
            "uc": (pedido.t_uc if cadastro else pedido.titular_vinculo_id.numero_identificacao)
            or "",
            "celular": celular_formatado(pedido.celular or titular.phone),
            # 29/10/2026 (dono): o celular da ficha abre o WhatsApp (só celular válido, não fixo)
            "whatsapp": bool(pedido.sudo()._gz_parado_numero()[0]),
            # FW2 (22/10/2026): o código confirmado chegou só por e-mail (o WhatsApp não aceitou o
            # envio) — o celular não foi provado: o selo discreto ao lado do celular.
            "celular_selo": SELO_CELULAR if pedido.celular_nao_confirmado else "",
            # o aviso do último código (o mesmo da tela da pessoa, para a recepção)
            "codigo_aviso": aviso_codigo_inteiro(pedido.codigo_aviso_equipe,
                                                 pedido.sudo().codigo_destinos),
            # 28/10/2026 (dono): o associado atingiu o limite de códigos — a recepção libera
            **self._gz_codigo_bloqueio(pedido),
            "endereco": nome_seguro(endereco),
            "convenio": nome_seguro(pedido.convenio_id.gz_adesao_nome or pedido.convenio_id.name
                                    or ""),
            "dependentes": dependentes, "fotos": fotos,
            "faltam": faltam, "alertas": self._gz_alertas(pedido),
            "estado": dict(pedido._fields["estado"].selection).get(pedido.estado, ""),
            # V3 (dono, 09/11 18:18): a UC digitada aparece inteira na ficha. V4 (dono, após 20:15):
            # o item da UC (`uc`) volta a pedir os 4 últimos números lidos na conta de luz
            "checklist": [{"n": n, "texto": texto, "foto": foto, "dados": dados,
                           "uc": cadastro and n == ITEM_UC}
                          for n, (texto, foto, dados) in enumerate(
                              self._gz_itens_checklist(pedido), 1)],
            "pode_pedir_foto": cadastro,
            # FR15: o assinado sem todas as fotos está no "Para conferir": o que falta, para a
            # tela dizer como resolver
            "faltam_fotos": self._gz_faltam_fotos_texto(pedido),
            # com a caixa "Falta: …" na tela, os avisos sem os de foto (não repetir)
            "alertas_sem_fotos": self._gz_alertas(pedido, sem_fotos=True),
            "termo_pdf": bool(self._gz_termo_assinado(pedido)),
            # R3: os termos do pedido com a vigência ("Substituído", "vale até…") e as saídas
            "termos": [{"nome": termo.name or "", "tipo": termo.tipo_id.name or "",
                        "situacao": pedido._gz_situacao_termo(termo)}
                       for termo in pedido._gz_termos_todos()],
            "devolvido": texto_seguro(pedido.gz_rc_devolvido_motivo or "", 300, dados=False)
            if pedido.gz_rc_devolvido_em else "",
            "pode_corrigir": self.env["gz.recepcao.acao"]._gz_pode_corrigir(pedido)[0],
            # 2611a: o que barra o Aprovar e a recepção resolve aqui (cada item com o seu botão)
            "resolver": self._gz_resolver(pedido),
            "nome_diverge": texto_seguro(pedido.sudo().gz_titular_divergente or "", 300,
                                         dados=False) if cadastro else "",
            "papel": bool(pedido.sudo().assinatura_papel),
        }

    @api.model
    def _gz_resolver(self, pedido):
        """2611a (UX-01, OD-01/02/04): os itens que barravam o Aprovar e mandavam a secretária ao
        backend — agora com a ação na ficha. [{"tipo", "texto", ...}]: `linha` (Conferir na
        recepção: tirar / usar o cadastro existente), `troca` (troca de celular a confirmar),
        `desistencia` (pedido para não seguir: só informa)."""
        registro = pedido.sudo()
        if registro.estado not in ESTADOS_ABERTOS:
            return []
        itens = []
        for linha in registro.dependente_ids.filtered(lambda l: l.situacao == "conferencia"):
            _pessoa, situacao, texto = linha._gz_cadastro_existente_situacao()
            itens.append({
                "tipo": "linha", "id": linha.id, "nome": nome_seguro(linha.nome or ""),
                "motivo": texto_seguro((linha.motivo or "").strip().rstrip("."), 250, dados=False),
                "pode_usar": situacao == "pode",
                # 2611b: o titular de contrato ativo ganha o caminho (aviso, cancelamento, inclusão)
                "cancelar": situacao == "titular",
                "texto": texto_seguro(texto, 600, dados=False)
                # C13 (O2D): a quarentena do plano também diz o porquê (a mesma frase da aprovação)
                if situacao in ("outra", "familia", "titular", "quarentena") else ""})
        if registro._gz_troca_a_confirmar():
            itens.append({"tipo": "troca", "texto": texto_seguro(
                registro.gz_troca_a_confirmar or "", 400, dados=False)})
        desistencia = self.env["gz.recepcao.acao"]._gz_desistencia_aberta(registro)
        if desistencia:
            itens.append({"tipo": "desistencia", "texto": "%s: registrado por %s. Não aprove; o "
                          "gestor encerra o pedido." % (desistencia.name,
                                                        desistencia.usuario_nome or "")})
        return itens

    # ── o histórico (gaveta) ────────────────────────────────────────────
    @api.model
    def _gz_quantas_notas(self, pedido):
        """Quantas anotações de pessoa há no pedido e no lead dele (o número do botão)."""
        anotacoes = self.env["gz.termo.link"].browse()._gz_anotacoes(pedido, pedido.lead_id)
        return sum(quantas for quantas, _ultima in anotacoes.values())

    @api.model
    def _gz_historico(self, pedido, unidade):
        """{"titulo", "itens": [{"marca", "autor", "texto", "quando"}], "mais", "anotacoes"} — o
        histórico mascarado da 1710d (`gz.termo.link._gz_historico`), do lead e do pedido."""
        # 27/10/2026 (política única de máscara): tela interna — os dados inteiros
        Link = self.env["gz.termo.link"].with_context(gz_dados_inteiros=True).browse()
        registros = [(pedido.lead_id, "CRM"), (pedido, "Pedido")] if pedido.lead_id \
            else [(pedido, "")]
        # Q16 / UIX-09 (11/11/2026): do lead, só as anotações de pessoa — mudança de estágio e
        # registro do sistema do CRM ("Um novo lead foi criado…") são encanamento, ficam no Odoo
        itens, mais = Link._gz_historico(
            registros, unidade, limite=HISTORICO_MAX,
            aceitar=lambda item, mensagem: mensagem.model != "crm.lead"
            or item.get("classe") == "anotacao")
        saida = []
        for item in itens:
            nota = item.get("classe") == "anotacao"
            quem = item.get("quem") or ""
            autor = ("Nota · %s" % quem) if nota and quem else (
                "%s · %s" % (item.get("tipo") or "Sistema", quem) if quem
                else (item.get("tipo") or "Sistema"))
            if item.get("origem"):
                autor = "%s (%s)" % (autor, item["origem"])
            saida.append({"marca": "gz-mk-nota" if nota else "gz-mk-sis", "autor": autor,
                          "texto": item.get("texto") or "", "quando": item.get("quando") or ""})
        return {"titulo": "%s · %s" % (self._gz_nome(pedido), pedido.name or ""),
                "itens": saida, "mais": mais}
