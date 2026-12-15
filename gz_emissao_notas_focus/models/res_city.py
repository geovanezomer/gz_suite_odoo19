# -*- coding: utf-8 -*-
"""
Código IBGE do município.

A NFS-e nacional identifica municípios pelo código IBGE de 7 dígitos, não
pelo nome. O ``res.city`` padrão do Odoo não traz esse campo — ele viria da
localização brasileira da OCA (``l10n_br_base``).

Como a base já tem os 5.570 municípios cadastrados por importação própria,
instalar o módulo da OCA criaria duplicatas em vez de complementar. Então o
campo é acrescentado aqui, com o **mesmo nome** que a OCA usa: se um dia o
``l10n_br_base`` for adotado, os dois convergem em vez de conflitar.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ResCity(models.Model):
    _inherit = "res.city"

    ibge_code = fields.Char(
        string="Código IBGE",
        size=7,
        index=True,
        help="Código de 7 dígitos do município no IBGE. Exigido pela NFS-e "
             "nacional para identificar prestador, tomador e local da "
             "prestação.",
    )

    @api.model
    def gz_carregar_ibge(self, mapa=None):
        """Preenche o código IBGE das cidades já cadastradas.

        Casa por nome normalizado + UF: acento, caixa e pontuação são
        ignorados, porque "Içara" e "Icara" precisam bater, assim como
        "Alta Floresta D'Oeste" e "Alta Floresta DOeste".

        Não cria nem apaga cidade nenhuma — apenas completa o que existe.
        Devolve o resumo, incluindo as que não casaram, para que divergência
        de grafia seja visível em vez de silenciosa.
        """
        if mapa is None:
            mapa = self._gz_mapa_ibge()
        if not mapa:
            raise UserError(_(
                "Nenhuma tabela de códigos IBGE disponível para carga."
            ))

        atualizadas, ja_tinham, sem_correspondencia = 0, 0, []
        cidades = self.with_context(active_test=False).search([
            ("country_id.code", "=", "BR"),
        ])
        for cidade in cidades:
            if cidade.ibge_code:
                ja_tinham += 1
                continue
            chave = "%s|%s" % (self._gz_normalizar(cidade.name),
                               (cidade.state_id.code or "").upper())
            codigo = mapa.get(chave)
            if codigo:
                cidade.ibge_code = codigo
                atualizadas += 1
            else:
                sem_correspondencia.append(
                    "%s / %s" % (cidade.name, cidade.state_id.code or "?"))

        _logger.info(
            "GZ IBGE: %s atualizadas, %s já tinham, %s sem correspondência",
            atualizadas, ja_tinham, len(sem_correspondencia))
        return {
            "atualizadas": atualizadas,
            "ja_tinham": ja_tinham,
            "sem_correspondencia": sem_correspondencia,
            "total": len(cidades),
        }

    @api.model
    def _gz_normalizar(self, nome):
        import re
        import unicodedata
        s = unicodedata.normalize("NFKD", nome or "")
        s = "".join(c for c in s if not unicodedata.combining(c))
        s = re.sub(r"[^a-zA-Z ]", " ", s)
        return re.sub(r"\s+", " ", s).strip().lower()

    @api.model
    def _gz_mapa_ibge(self):
        """Lê a tabela de códigos do arquivo de dados do módulo."""
        import csv
        import os
        caminho = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "municipios_ibge.csv")
        if not os.path.exists(caminho):
            return {}
        mapa = {}
        with open(caminho, encoding="utf-8") as arquivo:
            for linha in csv.DictReader(arquivo):
                chave = "%s|%s" % (self._gz_normalizar(linha["nome"]),
                                   (linha["uf"] or "").upper())
                mapa[chave] = linha["ibge"]
        return mapa

    @api.model
    def gz_action_carregar_ibge(self):
        """Botão: executa a carga e informa o resultado."""
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "gz_action_carregar_ibge", self.env.uid)
        resultado = self.gz_carregar_ibge()
        faltando = resultado["sem_correspondencia"]
        mensagem = _(
            "%(ok)s cidade(s) atualizada(s), %(ja)s já tinham código."
        ) % {"ok": resultado["atualizadas"], "ja": resultado["ja_tinham"]}
        if faltando:
            mensagem += _(
                " %(n)s sem correspondência: %(lista)s"
            ) % {"n": len(faltando), "lista": ", ".join(faltando[:8])}
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Carga de códigos IBGE"),
                "message": mensagem,
                "type": "warning" if faltando else "success",
                "sticky": bool(faltando),
            },
        }
