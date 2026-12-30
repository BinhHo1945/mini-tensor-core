// Purpose: Check the externally visible arbitration, reset and read protocol.
// Ports/Parameters: DUT pins have the same width and direction of observation
// as on mma_top. CORRUPTED enables silent failure counting for checker tests.
// Operation: Sample rising edges before updates and falling edges during reset.
// Derive timing and known C history from the observed pins.
`timescale 1ns / 1ps

module mma_sva #(
    parameter bit CORRUPTED = 1'b0
) (
    input logic clk, rst_n, start, busy, done, wr_en, rd_en,
    input logic [3:0] wr_addr,
    input logic [1:0] rd_addr,
    input logic [1023:0] wr_data, rd_data
);
    localparam int ASSERTION_COUNT = 18;
    int attempts [1:ASSERTION_COUNT] = '{default:0};
    int failures [1:ASSERTION_COUNT] = '{default:0};
    int canceled [1:ASSERTION_COUNT] = '{default:0};
    int edge_index = 0;
    int accepted_edge = -100;
    int aborted_edge = -100;
    int completion_reset_edge = -100;
    logic released;
    logic [1023:0] known_data [0:3];
    bit [3:0] known_c;
    bit [3:0] initialized_c;
    logic expected_read;
    logic [1023:0] expected_data;
    logic expected_collision;
    logic expected_ignored;
    logic expected_written;
    bit [3:0] last_written;
    bit [3:0] after_ignored;
    logic valid_read;
    logic expected_busy, expected_done;
    bit accepted_on_done;
    bit prior_done, prior_busy_start, prior_busy_request, prior_release_start;
    string test_id;
    int seed;
    wire accepted = rst_n && start && !busy;

    // Attach replay information to each assertion diagnostic.
    initial begin
        if (!$value$plusargs("TEST=%s", test_id)) test_id = "T01";
        if (!$value$plusargs("SEED=%d", seed)) seed = 1;
    end

    // Reconstruct the pending operation from sampled start and reset pins.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            if (expected_busy)
                aborted_edge <= edge_index;
            // E36 is idle for register retention even though reset cancels done.
            if (expected_done)
                completion_reset_edge <= edge_index;
            accepted_edge <= -100;
            released <= 1'b0;
            accepted_on_done <= 1'b0;
        end else begin
            released <= 1'b1;
            if (accepted) begin
                accepted_edge <= edge_index;
                accepted_on_done <= done;
            end
        end
    end

    // Derive exact status without observing the implementation's counters.
    always_comb begin
        expected_busy = edge_index - accepted_edge inside {[1:35]};
        expected_done = edge_index - accepted_edge == 36;
    end

    // Maintain independent state for reads whose value is known from port writes.
    always @(posedge clk) begin
        prior_done <= rst_n && done;
        prior_busy_start <= rst_n && busy && start;
        prior_busy_request <= rst_n && busy && (wr_en || rd_en);
        prior_release_start <= accepted && !released;
        edge_index <= edge_index + 1;
        if (!rst_n) begin
            if (aborted_edge == edge_index) begin
                known_c <= '0;
                initialized_c <= '0;
                last_written <= '0;
                after_ignored <= '0;
            end
            valid_read <= 1'b0;
            expected_read <= 1'b0;
            expected_collision <= 1'b0;
            expected_ignored <= 1'b0;
            expected_written <= 1'b0;
        end else begin
            valid_read <= rd_en && !busy && initialized_c[rd_addr];
            expected_read <= rd_en && !busy && known_c[rd_addr];
            expected_data <= known_data[rd_addr];
            expected_collision <= rd_en && !busy && wr_en && wr_addr == {2'b0, rd_addr} + 4'd6;
            expected_ignored <= after_ignored[rd_addr];
            expected_written <= last_written[rd_addr];
            if (!busy && wr_en && wr_addr inside {[4'd6:4'd9]})
                initialized_c[wr_addr - 4'd6] <= 1'b1;
            if (accepted) begin
                known_c <= '0;
                last_written <= '0;
                after_ignored <= '0;
            end else if (!busy && wr_en && wr_addr inside {[4'd6:4'd9]}) begin
                known_data[wr_addr - 4'd6] <= wr_data;
                known_c[wr_addr - 4'd6] <= 1'b1;
                last_written[wr_addr - 4'd6] <= 1'b1;
                after_ignored[wr_addr - 4'd6] <= 1'b0;
            end else if (!busy && wr_en && wr_addr >= 4'd10) begin
                after_ignored <= known_c;
            end
        end
    end

    // Remove reset-canceled temporal obligations from the nonvacuous pass count.
    always @(negedge rst_n) begin
        if (expected_busy || expected_done) begin
            canceled[1]++;
            if (accepted_on_done) canceled[6]++;
        end
        if (prior_done) canceled[3]++;
        if (prior_busy_start) canceled[7]++;
        if (prior_busy_request) canceled[8]++;
        if (prior_release_start) canceled[15]++;
    end

    // Record only actual antecedent opportunities at the reference sampling edge.
    always @(posedge clk) begin
        if (accepted) attempts[1]++;
        if (rst_n && done) begin
            attempts[2]++;
            attempts[3]++;
        end
        if (!rst_n) attempts[4]++;
        if (rst_n) attempts[5]++;
        if (accepted && done) attempts[6]++;
        if (rst_n && busy && start) attempts[7]++;
        if (rst_n && busy && (wr_en || rd_en)) attempts[8]++;
        if (rst_n && valid_read) attempts[9]++;
        if (rst_n && expected_read) attempts[10]++;
        if (rst_n && expected_read && expected_ignored) attempts[11]++;
        if (rst_n && expected_read && expected_written && !expected_collision) attempts[12]++;
        if (rst_n && aborted_edge >= 0 && edge_index - aborted_edge <= 36 && !expected_done) attempts[14]++;
        if (accepted && !released) attempts[15]++;
        if (!rst_n) attempts[16]++;
        if (rst_n) attempts[17]++;
        if (!rst_n && edge_index == completion_reset_edge) attempts[18]++;
    end

    // Sample reset between rising edges to catch a synchronous-only status clear.
    always @(negedge clk) begin
        if (!rst_n) attempts[13]++;
    end

    // Report assertion failures without interrupting a reproducible regression.
    task automatic fail_assertion(input int id, input string rule);
        failures[id]++;
        if (!CORRUPTED) begin
            $display("[FAIL] TEST=%s SEED=%0d assertion=A%02d edge=%0d cycle=%0d rule=%s",
                     test_id, seed, id, edge_index, edge_index - accepted_edge, rule);
            $display("[FAIL] expected busy=%b done=%b observed busy=%b done=%b", expected_busy,
                     expected_done, busy, done);
            if (id inside {[9:12]})
                $display("[FAIL] expected read=%h observed read=%h", expected_data, rd_data);
        end
    endtask

    // Check all live busy cycles and exact completion at the sampled 36th edge.
    A01: assert property (@(posedge clk) disable iff (!rst_n)
        accepted |-> ##1 (busy && !done)[*35] ##1 (!busy && done))
        else fail_assertion(1, "TIM-001 TIM-002 accepted operation");
    // Require a tracked operation for any completion.
    A02: assert property (@(posedge clk) disable iff (!rst_n) done |-> !busy && expected_done)
        else fail_assertion(2, "TIM-002 completion provenance");
    // Enforce a single-cycle pulse, including restart.
    A03: assert property (@(posedge clk) disable iff (!rst_n) done |=> !done)
        else fail_assertion(3, "TIM-002 one-cycle done");
    // Check reset values at every reset-low rising sample.
    A04: assert property (@(posedge clk) !rst_n |-> (!busy && !done))
        else fail_assertion(4, "RST-001 reset status");
    // Detect spurious idle activity and off-by-one completion.
    A05: assert property (@(posedge clk) disable iff (!rst_n)
        (busy === expected_busy) && (done === expected_done))
        else fail_assertion(5, "TIM-001 TIM-002 RST-002 tracked status");
    // Start in a done cycle shall restart the operation schedule.
    A06: assert property (@(posedge clk) disable iff (!rst_n)
        accepted && done |-> ##1 (busy && !done)[*35] ##1 (!busy && done))
        else fail_assertion(6, "TIM-005 TIM-006 completion restart");
    // Busy starts must preserve the next scheduled status.
    A07: assert property (@(posedge clk) disable iff (!rst_n)
        busy && start |=> (busy === expected_busy) && (done === expected_done))
        else fail_assertion(7, "TIM-004 ignored start");
    // Busy read and write requests must preserve operation timing.
    A08: assert property (@(posedge clk) disable iff (!rst_n)
        busy && (wr_en || rd_en) |=> (busy === expected_busy) && (done === expected_done))
        else fail_assertion(8, "TIM-007 TIM-011 ignored write or read");
    // Qualify registered data only after an eligible idle read.
    A09: assert property (@(posedge clk) disable iff (!rst_n) valid_read |-> !$isunknown(rd_data))
        else fail_assertion(9, "TIM-009 RST-007 known read response");
    // Compare a port-known C word against the pre-write image.
    A10: assert property (@(posedge clk) disable iff (!rst_n) expected_read |-> rd_data === expected_data)
        else fail_assertion(10, "IF-002 TIM-009 TIM-010 RST-004 read value");
    // Verify later reads after an illegal write address.
    A11: assert property (@(posedge clk) disable iff (!rst_n)
        expected_read && expected_ignored |-> rd_data === expected_data)
        else fail_assertion(11, "IF-003 ignored write retention");
    // Verify a later eligible read observes a documented C write.
    A12: assert property (@(posedge clk) disable iff (!rst_n)
        expected_read && expected_written && !expected_collision |-> rd_data === expected_data)
        else fail_assertion(12, "TIM-008 accepted write");
    // Check asynchronous status before a rising edge can clear it.
    A13: assert property (@(negedge clk) !rst_n |-> (!busy && !done))
        else fail_assertion(13, "RST-001 RST-002 asynchronous reset");
    // Reject an abandoned completion after releasing reset.
    A14: assert property (@(posedge clk) disable iff (!rst_n)
        aborted_edge >= 0 && edge_index - aborted_edge <= 36 && !expected_done |-> !done)
        else fail_assertion(14, "RST-002 abort suppresses completion");
    // Accept a valid start on the first sampled released edge.
    A15: assert property (@(posedge clk) disable iff (!rst_n) accepted && !released |=> busy)
        else fail_assertion(15, "RST-005 first released edge");
    // Keep the testbench host compliant with the reset write restriction.
    A16: assert property (@(posedge clk) !rst_n |-> !wr_en)
        else fail_assertion(16, "RST-006 host write restriction");
    // Disallow unknown status outside reset.
    A17: assert property (@(posedge clk) rst_n |-> !$isunknown({busy, done}))
        else fail_assertion(17, "TIM-001 TIM-002 known status");
    // Reset before the E36 sample must suppress the completion pulse.
    A18: assert property (@(posedge clk)
        !rst_n && edge_index == completion_reset_edge |-> (busy === 1'b0 && done === 1'b0))
        else fail_assertion(18, "RST-008 TIM-002 completion reset");

    // Export opportunities and failures for regression and checker self-test.
    task automatic report(input int report_fd);
        for (int id = 1; id <= ASSERTION_COUNT; id++)
            $fdisplay(report_fd, "%0d %0d %0d %0d", id, attempts[id], failures[id], canceled[id]);
    endtask

    // Return total assertion failures to the testbench exit check.
    function automatic int failure_count();
        int count = 0;
        for (int id = 1; id <= ASSERTION_COUNT; id++)
            count += failures[id];
        return count;
    endfunction
endmodule
