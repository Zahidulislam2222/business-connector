import SwiftUI

extension Seen where Value == Customer {
    @MainActor fileprivate var below: String {
        [value.company.or(value.address.firstLine), waiting ? Words.savedOnThisPhone : ""]
            .filter { !$0.isBlank }.joined(separator: ". ")
    }
}

extension Shelf {
    fileprivate func customers(_ search: String) -> [Seen<Customer>] {
        customers.filter { Say.matches(search, $0.value.name, $0.value.company, $0.value.address, $0.value.phone) }
    }
}

struct Customers: View {
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @State private var search = ""

    var body: some View {
        let found = shelf.customers(search)
        Page(Words.customers, pull: true) {
            Field(Words.search, $search)
            if found.isEmpty { Empty(search.isBlank ? Words.customersEmpty : Words.nothingFound) }
            Rows { ForEach(found) { seen in ListRow(seen.value.name, seen.below) { go.to(.customer(seen.id)) } } }
        } bottom: {
            MainButton(Words.addACustomer, icon: "plus") { go.to(.customer(nil)) }
        }
    }
}

struct CustomerScreen: View {
    let id: String?
    @Environment(Shelf.self) private var shelf

    var body: some View {
        let known = shelf.customer(id)
        if id != nil, known == nil { GonePage(title: Words.customer) } else { CustomerPage(known) }
    }
}

/// `opened` stays what the form was opened with, also when a newer version comes in: old words must never be saved on
/// the version of somebody else's change.
private struct CustomerPage: View {
    @State private var opened: Customer?
    @State private var form: Customer
    @State private var removing = false
    @Environment(Services.self) private var services
    @Environment(\.dismiss) private var dismiss

    init(_ known: Customer?) {
        _opened = State(initialValue: known)
        _form = State(initialValue: known ?? Customer(id: newId()))
    }

    var body: some View {
        Page(opened == nil ? Words.addACustomer : Words.customer) {
            CustomerFields(form: $form)
        } bottom: {
            MainButton(Words.save) {
                services.act({ try await services.store.save(form.tidy, opened: opened) }) { dismiss() }
            }.disabled(!form.isComplete)
        }
        .toolbar {
            if opened != nil {
                ToolbarItem(placement: .topBarTrailing) { BandButton(Words.remove) { removing = true } }
            }
        }
        .question(
            Words.removeQuestion(opened?.name ?? ""), Words.removeCustomerText, yes: Words.remove, asked: $removing
        ) { services.act({ try await services.store.remove(.customer, form.id) }) { dismiss() } }
    }
}

extension Customer {
    fileprivate var emailFits: Bool {
        email.isBlank || email.trimmed.wholeMatch(of: /[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+/) != nil
    }

    fileprivate var isComplete: Bool { !name.isBlank && emailFits }

    fileprivate var tidy: Customer {
        changed(self) {
            ($0.name, $0.company, $0.email) = (name.trimmed, company.trimmed, email.trimmed)
            ($0.phone, $0.address, $0.notes) = (phone.trimmed, address.trimmed, notes.trimmed)
        }
    }
}

private struct CustomerFields: View {
    @Binding var form: Customer

    var body: some View {
        Field(Words.name, $form.name)
        Field(Words.address, $form.address, longest: 500, lines: 3, hint: Words.addressHint)
        Field(Words.phone, $form.phone, longest: 40, keyboard: .phonePad)
        Field(
            Words.email, $form.email, longest: 254, keyboard: .emailAddress,
            problem: form.emailFits ? nil : Words.emailWrong)
        Field(Words.company, $form.company)
        Field(Words.customerNotes, $form.notes, longest: 4000, lines: 2)
    }
}

/// Who a note or a document is for.
struct CustomerChoice: View {
    let id: String?
    var enabled = true
    var onPaper = false
    let choose: (String?) -> Void
    @Environment(Shelf.self) private var shelf
    @State private var choosing = false

    var body: some View {
        let customer = shelf.customer(id)
        let name = customer?.name ?? (id == nil ? Words.chooseACustomer : Words.customerGone)
        let words = HStack(spacing: Space.medium) {
            VStack(alignment: .leading, spacing: 4) {
                Soft(Words.customer)
                Text(name).font(.headline)
                if let address = customer?.address, !address.isBlank { Soft(address) }
            }
            .multilineTextAlignment(.leading)
            Spacer(minLength: 0)
            if enabled { Further() }
        }.contentShape(Rectangle())
        Group {
            if enabled {
                let button = Button { choosing = true } label: { words }.buttonStyle(.plain)
                if onPaper { PaperPart(first: true) { button } } else { Block { button } }
            } else {
                if onPaper { PaperPart(first: true) { words } } else { Block { words } }
            }
        }
        .sheet(isPresented: $choosing) {
            CustomerPicker(canClear: id != nil) {
                choose($0)
                choosing = false
            }
        }
    }
}

private struct CustomerPicker: View {
    let canClear: Bool
    let pick: (String?) -> Void
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var search = ""
    @State private var adding = false
    @State private var form = Customer(id: newId())

    var body: some View {
        if adding {
            Sheet(Words.addACustomer) {
                CustomerFields(form: $form)
                MainButton(Words.save) {
                    let customer = form.tidy
                    services.act({ try await services.store.save(customer) }) { pick(customer.id) }
                }.disabled(!form.isComplete)
            }
        } else {
            Sheet(Words.chooseACustomer) {
                Field(Words.search, $search)
                Buttons {
                    SideButton(Words.addACustomer, icon: "plus") { adding = true }
                    if canClear { WordButton(Words.noCustomer) { pick(nil) } }
                }
                Rows {
                    ForEach(shelf.customers(search)) { seen in ListRow(seen.value.name, seen.below) { pick(seen.id) } }
                }
            }
        }
    }
}
