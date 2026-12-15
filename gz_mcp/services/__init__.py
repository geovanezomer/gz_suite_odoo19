# -*- coding: utf-8 -*-
##############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Technologies (odoo@cybrosys.com)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
from .bot_gateway_service import BotGatewayService, KeywordRouter, LLMRouter, MCPConnector

__all__ = ['BotGatewayService', 'KeywordRouter', 'LLMRouter', 'MCPConnector']

# ── Arquivos NÃO declarados, e o motivo ──────────────────────────────
#
# Existem neste diretório e não são importados aqui. Levantado pela
# varredura de consolidação; verificado que TAMBÉM não eram declarados
# no módulo original — não é regressão da fusão.
#
#   bot_gateway_service      serviço, importado direto (2 pontos)
#
# Consequência: o que declara modelo NUNCA é registrado pelo Odoo.
# Preservado como estava para a consolidação ser refatoração pura;
# habilitar exige avaliar o efeito, numa passada própria.
