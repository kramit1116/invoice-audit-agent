/** Amounts arrive as whole paise. They are only divided here, for display. */
export function rupees(paise: number, options: { paise?: boolean } = {}): string {
  const showPaise = options.paise ?? paise % 100 !== 0;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: showPaise ? 2 : 0,
    maximumFractionDigits: showPaise ? 2 : 0,
  }).format(paise / 100);
}

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const moment = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

export const formatDate = (iso: string) => day.format(new Date(`${iso}T00:00:00`));
export const formatMoment = (iso: string) => moment.format(new Date(iso));

const FIELD_NAMES: Record<string, string> = {
  supplier_name: "Supplier",
  supplier_gstin: "Supplier GSTIN",
  buyer_name: "Buyer",
  buyer_gstin: "Buyer GSTIN",
  invoice_number: "Invoice number",
  invoice_date: "Invoice date",
  po_number: "Order number",
  place_of_supply: "Place of supply",
  taxable_total: "Taxable total",
  cgst_rate: "CGST rate",
  cgst_amount: "CGST",
  sgst_rate: "SGST rate",
  sgst_amount: "SGST",
  igst_rate: "IGST rate",
  igst_amount: "IGST",
  round_off: "Round-off",
  grand_total: "Invoice total",
  description: "Description",
  hsn: "HSN",
  quantity: "Quantity",
  unit: "Unit",
  unit_price: "Unit price",
  taxable_value: "Value",
  gst_rate: "GST rate",
};

export function fieldName(path: string): string {
  const parts = path.split(".");
  const name = FIELD_NAMES[parts.at(-1) ?? ""] ?? path;
  return parts.length === 3 ? `Line ${Number(parts[1]) + 1} ${name.toLowerCase()}` : name;
}

const ACTIONS: Record<string, string> = {
  uploaded: "uploaded the file",
  audited: "checked the invoice",
  approved: "approved it",
  rejected: "rejected it",
  corrected: "corrected fields",
  payable_created: "sent it for payment",
  payment_refused: "refused a second payment",
  processing_failed: "could not process it",
  requeued: "queued it again",
  user_added: "added an account",
  user_disabled: "switched off an account",
  user_enabled: "switched on an account",
};

export const actionText = (action: string) => ACTIONS[action] ?? action.replaceAll("_", " ");
export const plural = (count: number, one: string, many = `${one}s`) =>
  `${count} ${count === 1 ? one : many}`;
