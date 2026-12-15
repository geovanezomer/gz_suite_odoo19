# -*- coding: utf-8 -*-
from . import models
from . import controllers
from . import wizard

# Import hooks from payment_provider (Mercado Pago pattern)
from .models.payment_provider import post_init_hook, uninstall_hook
