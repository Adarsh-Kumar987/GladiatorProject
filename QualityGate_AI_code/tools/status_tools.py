"""Plain-language NCR status and lot lines for the chat and the MCP server."""
import config


def status_line(ncr_id, ncr, supplier_id=None):
    if ncr is None or (supplier_id is not None and ncr.get("supplier_id") != supplier_id):
        return config.UNKNOWN_NCR_MESSAGE.format(ncr_id=ncr_id)
    status = ncr["status"]
    text = config.STATUS_TEMPLATE.format(
        ncr_id=ncr["ncr_id"],
        status_label=config.STATUS_LABELS[status],
        updated_on=str(ncr["updated_at"])[:10],
    )
    if status in config.DISPOSED_STATUSES and ncr.get("disposition_cost") is not None:
        text += " " + config.FIGURE_TEMPLATE.format(amount=f"{float(ncr['disposition_cost']):,.2f}")
    return text


def lot_line(lot_id, lot, part, ncr_count, supplier_id=None):
    if lot is None or (supplier_id is not None and lot.get("supplier_id") != supplier_id):
        return config.UNKNOWN_LOT_MESSAGE.format(lot_id=lot_id)
    return config.LOT_TEMPLATE.format(
        lot_id=lot["lot_id"],
        quantity=f"{int(lot['quantity']):,}",
        part_no=lot["part_no"],
        description=part["description"] if part else "",
        supplier_id=lot["supplier_id"],
        received_date=lot["received_date"],
        ncrs=ncr_count,
    )
