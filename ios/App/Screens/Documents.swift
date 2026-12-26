import SwiftUI

struct Documents: View {
    private enum Filter: CaseIterable {
        case open, drafts, unpaid, all

        var words: String {
            switch self {
            case .open: Words.filterOpen
            case .drafts: Words.filterDrafts
            case .unpaid: Words.filterUnpaid
            case .all: Words.filterAll
            }
        }

        func fits(_ document: Document) -> Bool {
            switch self {
            case .open:
                [States.draft, States.issued, States.accepted].contains(document.state)
                    && document.kind != Kinds.creditNote
            case .drafts: document.state == States.draft
            case .unpaid: document.kind == Kinds.invoice && document.state == States.issued
            case .all: true
            }
        }
    }

    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @State private var filter = Filter.open
    @State private var search = ""

    var body: some View {
        let found = shelf.documents.filter {
            let document = $0.value
            return filter.fits(document) && Say.matches(
                search, document.number, document.about, document.customer?.name, document.customer?.company,
                shelf.customer(document.customerId)?.name)
        }
        Page(Words.documents, pull: true, long: true) {
            Buttons { ForEach(Filter.allCases, id: \.self) { each in Chip(each.words, each == filter) { filter = each } } }
            Field(Words.search, $search)
            if found.isEmpty { Empty(search.isBlank ? Words.documentsEmpty : Words.nothingFound) }
            ForEach(found) { DocumentCard(seen: $0) }
        } bottom: {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Space.small) { new }
                VStack(spacing: Space.small) { new }
            }
        }
    }

    @ViewBuilder private var new: some View {
        SideButton(Words.newInvoice, wide: true, tall: 54) { make(Kinds.invoice) }
        MainButton(Words.newQuote) { make(Kinds.quote) }
    }

    private func make(_ kind: String) {
        let document = Document(new: kind, for: shelf.profile)
        services.make({ try await services.store.save(document) }) { go.to(.draft(document.id)) }
    }
}
