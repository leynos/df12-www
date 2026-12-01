//! Fragmentation, reassembly, and memory budgets.

use std::{
    num::NonZeroUsize,
    sync::{Arc, Mutex},
    time::Duration,
};

use wireframe::{
    app::{BudgetBytes, Envelope, Handler, MemoryBudgets, WireframeApp},
    codec::LengthDelimitedFrameCodec,
    fragment::{
        FragmentHeader, FragmentIndex, FragmentationConfig, Fragmenter, MessageId, Reassembler,
    },
    serializer::{BincodeSerializer, Serializer},
    testkit::drive_with_fragments,
};

#[test]
fn a_long_message_crosses_in_three_fragments() {
    // ANCHOR: fragmenter
    let fragmenter = Fragmenter::new(NonZeroUsize::new(512).expect("non-zero"));
    let message = [7_u8; 1400];
    let batch = fragmenter.fragment_bytes(message).expect("fragment");
    assert_eq!(batch.len(), 3);

    let last = batch.fragments().last().expect("a final fragment");
    assert!(last.header().is_last_fragment());
    // ANCHOR_END: fragmenter
}

#[test]
fn the_reassembler_rejoins_in_order() {
    // ANCHOR: reassembler
    let cap = NonZeroUsize::new(4096).expect("non-zero");
    let mut reassembler = Reassembler::new(cap, Duration::from_secs(30), None, None);
    let id = MessageId::new(9);

    let first = FragmentHeader::new(id, FragmentIndex::zero(), false);
    assert!(
        reassembler
            .push(first, [1_u8; 8])
            .expect("accepted")
            .is_none()
    );

    let second = FragmentHeader::new(id, FragmentIndex::new(1), true);
    let whole = reassembler
        .push(second, [2_u8; 8])
        .expect("accepted")
        .expect("the final fragment completes the message");
    assert_eq!(
        whole.payload(),
        &[1_u8; 8].into_iter().chain([2_u8; 8]).collect::<Vec<_>>()
    );
    // ANCHOR_END: reassembler
}

#[test]
fn the_frame_budget_also_caps_what_a_peer_can_leave_unfinished() {
    // ANCHOR: caps
    let limit = NonZeroUsize::new(16 * 1024).expect("non-zero");
    let config = FragmentationConfig::for_frame_budget(1024, limit, Duration::from_secs(30))
        .expect("the budget covers the fragment header");

    // At most min(frame budget, 64) partial messages at once...
    assert_eq!(
        config.max_concurrent_partials.map(NonZeroUsize::get),
        Some(64)
    );
    // ...holding at most the larger of 64 frames and one whole message.
    assert_eq!(
        config.max_buffered_bytes.map(NonZeroUsize::get),
        Some(64 * 1024)
    );
    // ANCHOR_END: caps
}

// ANCHOR: budgets
fn budgets() -> MemoryBudgets {
    let bytes = |n: usize| BudgetBytes::new(NonZeroUsize::new(n).expect("non-zero"));
    MemoryBudgets::new(bytes(16 * 1024), bytes(64 * 1024), bytes(48 * 1024))
}
// ANCHOR_END: budgets

#[tokio::test]
async fn handlers_receive_the_whole_message() {
    // ANCHOR: enable
    let received = Arc::new(Mutex::new(Vec::new()));
    let handler_received = Arc::clone(&received);
    let echo: Handler<Envelope> = Arc::new(move |env: &Envelope| {
        *handler_received.lock().expect("record request") = env.payload_bytes().to_vec();
        Box::pin(async {})
    });
    let app: WireframeApp = WireframeApp::new()
        .expect("builder")
        .enable_fragmentation()
        .memory_budgets(budgets())
        .route(1, echo)
        .expect("a route");
    // ANCHOR_END: enable

    let request = Envelope::new(1, Some(1), vec![0xAB; 2000]);
    let wire = BincodeSerializer.serialize(&request).expect("encode");
    let fragmenter = Fragmenter::new(NonZeroUsize::new(256).expect("non-zero"));

    let codec = LengthDelimitedFrameCodec::new(1024);
    let replies = drive_with_fragments(app, &codec, &fragmenter, wire.clone())
        .await
        .expect("the app answers");
    assert!(
        received.lock().expect("read request").as_slice() == wire,
        "the handler receives the exact reassembled message"
    );
    assert!(!replies.is_empty());
}
