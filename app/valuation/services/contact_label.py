"""A contact's label as valuation denormalises it (rule 2): the company, else
the person's name, else the contact number. Its own module so that
`contract_carry` and `valuation` both read it without importing each other."""


def resolve_contact_label(contact) -> str:
    if contact.company_name:
        return contact.company_name
    return " ".join(part for part in [contact.first_name, contact.last_name] if part) or contact.contact_number
