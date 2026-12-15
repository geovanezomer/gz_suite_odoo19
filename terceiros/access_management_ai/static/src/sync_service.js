/** Copyright (C) NexGen Solutions */
/** @odoo-module */

import { registry } from "@web/core/registry";
import { session } from "@web/session";

export const accessManagementSyncService = {
    dependencies: ["orm"],
    async start(env, { orm }) {
        if (!session.uid) return;
        try {
            const result = await orm.call("res.users", "get_access_restrictions", [[]]);
            if (result) {
                session.access_management_ai = result;
            }
        } catch (e) {
            // fail silently if offline or session expired
            console.warn("Failed to sync access management rules on startup", e);
        }
    }
};

// Add this service to run early. Using sequence 1 or similar if needed.
registry.category("services").add("access_management_sync", accessManagementSyncService);
