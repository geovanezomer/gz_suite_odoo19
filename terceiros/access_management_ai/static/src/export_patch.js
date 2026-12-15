/** Copyright (C) NexGen Solutions */
/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { ListController } from "@web/views/list/list_controller";
import { getModelRestrictions } from "./access_management";

patch(ListController.prototype, {
    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems(...arguments);
        const restrictions = getModelRestrictions(this.props.resModel);
        
        if (restrictions.hide_export && items.export) {
            // Disable or completely remove the export action from the cog menu
            items.export.isAvailable = () => false;
        }
        
        return items;
    }
});
