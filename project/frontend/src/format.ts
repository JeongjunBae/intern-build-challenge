import type { Value } from './types';

export const fieldLabels: Record<string, string> = { address: 'Address', city: 'City', state: 'State', zip: 'ZIP code', property_type: 'Property type', beds: 'Bedrooms', baths: 'Bathrooms', sqft: 'Floor area', year_built: 'Year built', lot_sqft: 'Lot size', list_price: 'Listing price', arv_estimate: 'ARV estimate', repair_estimate: 'Repair estimate', rent_estimate_monthly: 'Monthly rent estimate', days_listed: 'Days listed', status: 'Listing status', listed_date: 'Listing date', source: 'Source' };
const currencies = new Set(['list_price', 'arv_estimate', 'repair_estimate', 'rent_estimate_monthly']);
export const numberFormat = new Intl.NumberFormat('en-US');
const currencyFormat = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 });

export function valueText(field: string, value: Value | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  if (field === 'year_built') return String(value);
  if (typeof value === 'number') return currencies.has(field) ? currencyFormat.format(value) : numberFormat.format(value);
  return value;
}

export function displayValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}
