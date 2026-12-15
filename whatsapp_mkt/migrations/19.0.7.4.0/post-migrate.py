# -*- coding: utf-8 -*-


def migrate(cr, version):
    cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s",
               ("wl.test_mode",))
    if not cr.fetchone():
        cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s",
                   ("gz_clinica_wa.test_mode",))
        antigo = cr.fetchone()
        if antigo and str(antigo[0]).lower() in ("true", "1"):
            cr.execute("INSERT INTO ir_config_parameter (key, value, "
                       "create_date, write_date) VALUES (%s, %s, now(), "
                       "now())", ("wl.test_mode", "True"))
    cr.execute("DELETE FROM ir_config_parameter WHERE key = %s",
               ("gz_clinica_wa.test_mode",))
