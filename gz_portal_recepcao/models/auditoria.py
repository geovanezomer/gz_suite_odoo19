# -*- coding: utf-8 -*-
"""Obra 0811, O5 (padrão em vigor: o mockup aprovado; ENG-REL §3.4, Q-REL-6, CD-V3 Q7): a Auditoria
da área é "quem fez o quê, e quando" na UNIDADE da sessão — Aprovou, Devolveu, Editou, Encerrou e
Enviou ao convênio (o "Sim, enviei" dos três relatórios). Só leitura, pela porta.

* Fonte: o registro da área (`gz.recepcao.log`, imutável, 12 meses), SÓ os atos de negócio desta
  lista — nunca os de acesso (viu foto, buscou, abriu o pedido, viu o telefone, WhatsApp), nem IP
  nem navegador. A recepcionista vê o que as colegas da unidade fizeram (o mesmo que cada uma já vê
  no histórico do pedido); a unidade é a da sessão, nunca parâmetro.
* O detalhe é texto do SERVIDOR (rótulo fixo, contagem), nunca o que alguém digitou: o motivo do
  "Não aprovar" pelo código M1–M5, o do "declinou" pela lista da unidade, o envio pelo tipo e
  período.
* As ações novas da obra (Atualizar contato, Registrar para o gestor, Completar CPF…) aparecem só
  em "Todas", pelo nome (PRD §2.3): quem cria o ato acrescenta a chave em
  `_gz_auditoria_outros_atos` (`_inherit` + `super()`).
"""
import re

import pytz

from odoo import api, models
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro

from .acoes import MOTIVOS
from .relatorio import LINHAS_MAXIMO

#: (chave do chip, rótulo, tom do selo, atos do registro) — a ordem dos chips
ACOES_AUDITORIA = (
    ("aprovou", "Aprovou", "ok", ("aprovou",)),
    ("devolveu", "Devolveu", "alerta", ("devolveu", "pediu_foto")),
    ("editou", "Editou", "info", ("corrigiu", "editou_contrato")),
    ("encerrou", "Encerrou", "perigo", ("nao_aprovou", "nao_fui_eu", "ligou", "saida_anexou")),
    ("enviou", "Enviou ao convênio", "neutro", ("confirmou_envio", "desfez_envio")),
)
GRUPOS_AUDITORIA = ("todas",) + tuple(chave for chave, _r, _t, _a in ACOES_AUDITORIA)
#: só o "declinou" da ligação encerra o pedido (os outros resultados não são encerramento)
LIGOU_ENCERROU = "%:declinou%"
#: atos cujo detalhe é o número do termo de saída
ATOS_DO_TERMO = ("saida_anexou", "saida_salvou")
#: linhas na tela (o resto: "Exportar" ou um período menor)
AUDITORIA_LINHAS = 200


class GzRecepcaoConsultaAuditoria(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_auditoria_outros_atos(self):
        """Os atos de negócio que aparecem só em "Todas", pelo nome do registro. Quem cria um ato
        novo de negócio (que a recepção pode ver) acrescenta aqui com `super()`."""
        return ("saida_salvou",)

    @api.model
    def _gz_auditoria_dominio(self, grupo):
        """O domínio dos atos do chip `grupo` ("todas" = todos os chips + os outros atos)."""
        atos = [ato for chave, _r, _t, lista in ACOES_AUDITORIA
                if grupo in ("todas", chave) for ato in lista]
        if grupo == "todas":
            atos += list(self._gz_auditoria_outros_atos())
        sem_ligacao = [ato for ato in atos if ato != "ligou"]
        dominio = Domain("ato", "in", sem_ligacao)
        if "ligou" in atos:
            dominio |= Domain("ato", "=", "ligou") & Domain("campo", "=like", LIGOU_ENCERROU)
        return dominio

    @api.model
    def _gz_auditoria(self, unidade, grupo="todas", inicio=None, fim=None,
                      limite=AUDITORIA_LINHAS):
        """{"linhas": [{"quando", "acao", "selo", "pedido", "titular", "por", "detalhe"}],
        "contagem": {grupo: n}, "total", "mais"} — da mais nova para a mais antiga, do período
        (calendário da unidade), só desta unidade."""
        grupo = grupo if grupo in GRUPOS_AUDITORIA else "todas"
        Log = self.env["gz.recepcao.log"].sudo()
        desde, ate = self.env["gz.recepcao.relatorio"]._gz_limites_utc(unidade, inicio, fim)
        base = Domain("empresa_id", "=", unidade.id) & Domain("data", ">=", desde) \
            & Domain("data", "<", ate)
        contagem = {chave: Log.search_count(base & self._gz_auditoria_dominio(chave))
                    for chave in GRUPOS_AUDITORIA}
        limite = min(limite, LINHAS_MAXIMO)
        registros = Log.search(base & self._gz_auditoria_dominio(grupo), order="data desc, id desc",
                               limit=limite)
        rotulos = self._gz_auditoria_rotulos()
        return {"linhas": [self._gz_auditoria_linha(unidade, registro, rotulos)
                           for registro in registros],
                "contagem": contagem, "total": contagem[grupo],
                "mais": max(contagem[grupo] - len(registros), 0)}

    @api.model
    def _gz_auditoria_rotulos(self):
        """{ato: (rótulo do selo, tom)} — o do chip; os "outros atos", pelo nome do registro."""
        rotulos = {}
        for _chave, rotulo, tom, atos in ACOES_AUDITORIA:
            for ato in atos:
                rotulos[ato] = (rotulo, tom)
        rotulos["desfez_envio"] = ("Desfez o envio", "neutro")
        nomes = dict(self.env["gz.recepcao.log"]._fields["ato"].selection)
        for ato in self._gz_auditoria_outros_atos():
            rotulos.setdefault(ato, (nomes.get(ato, ato), "neutro"))
        return rotulos

    @api.model
    def _gz_auditoria_linha(self, unidade, registro, rotulos):
        acao, tom = rotulos.get(registro.ato, (registro.ato, "neutro"))
        pedido = registro.pedido_id
        numero = registro.referencia or ""
        titular = self._gz_nome(pedido) if pedido else ""
        if registro.ato in ATOS_DO_TERMO and registro.campo:
            termo = self.env["gz.contrato"].sudo().search(
                [("name", "=", registro.campo), ("company_id", "=", unidade.id),
                 ("gz_rc_saida", "!=", False)], limit=1)
            if termo:
                numero = termo.name or numero
                titular = nome_seguro(termo._gz_rc_saida_titular()[0] or "")
        local = pytz.utc.localize(registro.data).astimezone(unidade._gz_fuso())
        por = registro.usuario_nome or ""
        if registro.uid_real_id:
            por += " (pelo administrador)"
        return {"quando": local.strftime("%d/%m %H:%M"), "acao": acao, "selo": tom,
                "pedido": numero or "—", "titular": titular or "—", "por": por or "—",
                "detalhe": self._gz_auditoria_detalhe(registro)}

    @api.model
    def _gz_auditoria_detalhe(self, registro):
        """O detalhe em texto do servidor (rótulos fixos e contagens; nada digitado)."""
        ato, campo = registro.ato, registro.campo or ""
        if ato == "aprovou":
            return "Conferido e aprovado"
        if ato == "devolveu":
            return "Devolvido para corrigir"
        if ato == "pediu_foto":
            return "Pediu foto nova%s" % (": %s" % campo if campo else "")
        if ato == "corrigiu":
            achado = re.match(r"(\d+) altera", campo)
            if achado:
                n = int(achado.group(1))
                return "Corrigiu: %d %s" % (n, "alteração" if n == 1 else "alterações")
            return "Corrigiu o pedido (termo novo)"
        if ato == "editou_contrato":
            partes = " · ".join(parte.strip() for parte in campo.split("+") if parte.strip())
            return "Editar contrato: %s" % partes if partes else "Editar contrato"
        if ato == "nao_aprovou":
            motivo = {codigo: rotulo for codigo, rotulo, _a, _m in MOTIVOS}.get(campo, "")
            return "Não aprovado: %s" % motivo.replace(" (escrever)", "") if motivo \
                else "Não aprovado"
        if ato == "nao_fui_eu":
            return "Bloqueado: o associado diz que não fez o pedido"
        if ato == "ligou":
            partes = campo.split(":", 2)
            return "Declinou na ligação: %s" % partes[2] if len(partes) == 3 \
                else "Declinou na ligação"
        if ato == "saida_anexou":
            return "Termo de saída assinado: a saída foi feita"
        if ato == "confirmou_envio":
            return campo or "Marcou o relatório como enviado"
        if ato == "desfez_envio":
            return ("Desfez o \"Sim\" do \"Já enviou?\": %s" % campo) if campo \
                else "Desfez o \"Sim\" do \"Já enviou?\""
        return ""
