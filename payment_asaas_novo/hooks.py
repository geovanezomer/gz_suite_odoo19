# -*- coding: utf-8 -*-
"""
DEPRECATED: hooks.py mantido para compatibilidade.

Os hooks agora residem em models/payment_provider.py seguindo o padrão Mercado Pago.
Este arquivo será removido em versões futuras.
"""
import logging

_logger = logging.getLogger(__name__)


def post_init_hook(cr, registry):
    """
    DEPRECATED: Importa e executa hook do payment_provider.py
    """
    from odoo import SUPERUSER_ID
    from odoo.api import Environment
    
    env = Environment(cr, SUPERUSER_ID, {})
    
    # Import and execute the real hook
    from .models.payment_provider import post_init_hook as real_post_init_hook
    return real_post_init_hook(env)


def uninstall_hook(cr, registry):
    """
    DEPRECATED: Importa e executa hook do payment_provider.py
    """
    from odoo import SUPERUSER_ID
    from odoo.api import Environment
    
    env = Environment(cr, SUPERUSER_ID, {})
    
    # Import and execute the real hook
    from .models.payment_provider import uninstall_hook as real_uninstall_hook
    return real_uninstall_hook(env)
