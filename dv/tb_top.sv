// Purpose: Verify one mma_top through its public ports.
// What this testbench checks:
//   T01 Appendix A; T02 fragment layout; T03 numeric classes and specials;
//   T04 alignment and rounding; T05 exhaustive operands; T06 idle reads;
//   T07 busy interference; T08 arbitration; T09 held start; T10 reset;
//   T11 corner-weighted arithmetic; T12 mixed-operation soak.
// Ports/Parameters: No external ports. +TEST and +SEED select replay.
// Clock: 100 MHz, period 10 ns. Drive and sample around the falling edge.
// Operation: Compare an ordered stream of expected status and qualified read
// words at the negedge that precedes their spec-numbered rising edges.
// Notes: cycles.txt is required in the simulation directory. +VERBOSE prints
// each cycle, +WAVE records VCD, and +FAULT exercises one checker.
`timescale 1ns / 1ps

module tb_top;
    // Time and clock constants
    localparam int CLK_PERIOD = 10;
    localparam int MAX_CYCLES = 2000000;

    // Declare inputs
    logic clk;
    logic rst_n;                   // Active-low, asynchronous assert.
    logic start, cfg_bf16, wr_en, rd_en;
    logic [3:0] wr_addr;
    logic [1:0] rd_addr;
    logic [1023:0] wr_data;

    // Declare outputs
    logic busy, done;
    logic [1023:0] rd_data;

    // Variables for error counting
    int errors, faults_caught, last_cycles;
    int seed, fault, vector_fd, assertion_fd;
    string test_id;
    bit verbose, measure_en;
    bit prev_done, prev_busy_start, prev_busy_request;
    logic exp_busy, exp_done, exp_valid;
    logic [1023:0] exp_data;
    int spec_cycle, corrupt_cycle;
    logic corrupt_busy, corrupt_done, corrupt_write;
    logic [1023:0] corrupt_data;
    int observed_start_edge = -100;
    int observed_busy [1:35] = '{default:0};
    int observed_busy_start [1:35] = '{default:0};
    int observed_busy_write [1:35][0:15] = '{default:'{default:0}};
    int observed_latency = 0;
    int observed_read_address [4] = '{default:0};
    int observed_done_read [4] = '{default:0};
    int observed_format_transition [2][2] = '{default:'{default:0}};
    int observed_done_start = 0;
    int previous_format = -1;

    // Instantiate DUT (Design under Test)
    mma_top dut (
        .clk(clk), .rst_n(rst_n), .start(start), .cfg_bf16(cfg_bf16),
        .wr_en(wr_en), .wr_addr(wr_addr), .wr_data(wr_data), .rd_en(rd_en),
        .rd_addr(rd_addr), .busy(busy), .done(done), .rd_data(rd_data)
    );

    // Black-box assertions and their fault-injection counterpart.
    mma_sva protocol_checker (
        .clk(clk), .rst_n(rst_n), .start(start), .busy(busy), .done(done),
        .wr_en(wr_en), .wr_addr(wr_addr), .wr_data(wr_data),
        .rd_en(rd_en), .rd_addr(rd_addr), .rd_data(rd_data)
    );
    mma_sva #(.CORRUPTED(1'b1)) corrupt_checker (
        .clk(clk), .rst_n(rst_n), .start(start), .busy(corrupt_busy), .done(corrupt_done),
        .wr_en(corrupt_write), .wr_addr(wr_addr), .wr_data(wr_data),
        .rd_en(rd_en), .rd_addr(rd_addr), .rd_data(corrupt_data)
    );

    // Clock Generation (period 10 ns)
    initial clk = 1'b0;
    always #(CLK_PERIOD/2) clk = ~clk;

    // Stop a malformed or stuck run.
    initial begin
        #(CLK_PERIOD * MAX_CYCLES);
        $display("TIMEOUT: testbench did not finish TEST=%s SEED=%0d", test_id, seed);
        $stop;
    end

    // Perturb only the copy of the pin interface used for the checker self-test.
    always_comb begin
        corrupt_busy = busy;
        corrupt_done = done;
        corrupt_write = wr_en;
        corrupt_data = rd_data;
        case (fault)
            1, 6, 15: if (exp_busy) corrupt_busy = 1'b0;
            2, 14: if (rst_n && !exp_busy && !exp_done) corrupt_done = 1'b1;
            3: if (prev_done) corrupt_done = 1'b1;
            4, 13: if (!rst_n) corrupt_busy = 1'b1;
            5: if (rst_n && !exp_busy && !exp_done && corrupt_cycle > 3) corrupt_busy = 1'b1;
            7: if (prev_busy_start) corrupt_done = !exp_done;
            8: if (prev_busy_request) corrupt_done = !exp_done;
            9: if (exp_valid) corrupt_data[0] = 1'bx;
            10, 11, 12: if (exp_valid) corrupt_data[0] = ~rd_data[0];
            16: if (!rst_n) corrupt_write = 1'b1;
            17: if (rst_n && !exp_busy) corrupt_busy = 1'bx;
            18: if (!rst_n && spec_cycle === 36) corrupt_done = 1'b1;
            default: begin end
        endcase
    end

    // Drive one vector record and hold through its associated rising edge.
    task automatic drive_cycle();
        int fields;
        logic next_reset, next_start, next_format, next_wr, next_rd;
        logic [3:0] next_wr_addr;
        logic [1:0] next_rd_addr;
        logic [1023:0] next_wr_data;
        logic next_busy, next_done, next_valid;
        logic [1023:0] next_exp_data;
        int next_spec_cycle;
        fields = $fscanf(vector_fd, "%d %d %d %d %h %h %d %h %d %d %d %h %d",
            next_reset, next_start, next_format, next_wr, next_wr_addr, next_wr_data,
            next_rd, next_rd_addr, next_busy, next_done, next_valid, next_exp_data, next_spec_cycle);
        if (fields !== 13) begin
            if (!$feof(vector_fd) || fields > 0) begin
                $display("[FAIL] TEST=%s SEED=%0d malformed vector edge=%0d fields=%0d",
                         test_id, seed, last_cycles, fields);
                errors++;
            end
            measure_en = 1'b0;
            return;
        end
        // Apply reset after the previous edge and allow an asynchronous probe
        // at the falling edge before the next rising sample. The first record
        // is already in reset and uses the initial time-zero falling phase.
        if (next_reset !== rst_n) begin
            @(posedge clk);
            #1;
            // The preceding rising edge has sampled the old pins.
            if (!next_reset) wr_en = 1'b0;
            rst_n = next_reset;
        end
        @(negedge clk);
        prev_done = exp_done;
        prev_busy_start = exp_busy && start;
        prev_busy_request = exp_busy && (rd_en || wr_en);
        start = next_start;
        cfg_bf16 = next_format;
        wr_en = next_wr;
        wr_addr = next_wr_addr;
        wr_data = next_wr_data;
        rd_en = next_rd;
        rd_addr = next_rd_addr;
        // Randomize inactive address pins to check the enable qualification.
        if (!wr_en) wr_addr = 4'($urandom_range(15));
        if (!rd_en) rd_addr = 2'($urandom_range(3));
        // Busy requests are intentionally ignored, so these random choices
        // preserve the independently generated arithmetic result stream.
        if (test_id == "T11" && next_busy) begin
            if ($urandom_range(7) === 0) start = 1'b1;
            if ($urandom_range(7) === 0) begin
                wr_en = 1'b1;
                wr_addr = 4'($urandom_range(15));
                for (int lane = 0; lane < 32; lane++)
                    wr_data[32*lane +: 32] = $urandom();
            end
        end
        exp_busy = next_busy;
        exp_done = next_done;
        exp_valid = next_valid;
        exp_data = next_exp_data;
        spec_cycle = next_spec_cycle;
        corrupt_cycle = last_cycles;
        last_cycles++;
        measure_en = 1'b1;
        #3;
    endtask

    // Score control bits with a distinct diagnostic for each protocol value.
    task automatic chk_status(input logic actual, input logic expected, input string signal_name,
                              input string requirement, input bit injected);
        if (actual !== expected) begin
            if (injected) faults_caught++;
            else begin
                $display("[FAIL] TEST=%s SEED=%0d edge=%0d cycle=%0d %s expected=%b observed=%b spec=%s",
                         test_id, seed, last_cycles - 1, spec_cycle, signal_name, expected, actual, requirement);
                errors++;
            end
        end
    endtask

    // Compare lane values individually so a mismatch can be directly replayed.
    task automatic chk_read(input logic [1023:0] actual, input logic [1023:0] expected,
                            input bit injected);
        for (int lane = 0; lane < 32; lane++) begin
            if (actual[32*lane +: 32] !== expected[32*lane +: 32]) begin
                if (injected) faults_caught++;
                else begin
                    $display("[FAIL] TEST=%s SEED=%0d edge=%0d cycle=%0d lane=%0d expected=%h observed=%h spec=5,6.5",
                             test_id, seed, last_cycles - 1, spec_cycle, lane,
                             expected[32*lane +: 32], actual[32*lane +: 32]);
                    errors++;
                end
            end
        end
    endtask

    // Report unknown data only for a qualified, initialized read response.
    task automatic chk_known(input logic [1023:0] actual, input bit injected);
        if ($isunknown(actual)) begin
            if (injected) faults_caught++;
            else begin
                $display("[FAIL] TEST=%s SEED=%0d edge=%0d cycle=%0d expected=known observed=%h spec=6.5",
                         test_id, seed, last_cycles - 1, spec_cycle, actual);
                errors++;
            end
        end
    endtask

    // Count observed protocol events independently of the vector manifest.
    task automatic count_protocol();
        int age;
        age = last_cycles - 1 - observed_start_edge;
        if (!rst_n) begin
            observed_start_edge = -100;
            return;
        end
        if (busy === 1'b1 && age inside {[1:35]}) begin
            observed_busy[age]++;
            if (start) observed_busy_start[age]++;
            if (wr_en) observed_busy_write[age][wr_addr]++;
        end
        if (done === 1'b1 && age === 36)
            observed_latency++;
        if (rd_en && busy === 1'b0) begin
            observed_read_address[rd_addr]++;
            if (done === 1'b1) observed_done_read[rd_addr]++;
        end
        if (start && busy === 1'b0) begin
            observed_start_edge = last_cycles - 1;
            if (done === 1'b1) observed_done_start++;
            if (previous_format >= 0) observed_format_transition[previous_format][cfg_bf16]++;
            previous_format = int'(cfg_bf16);
        end
    endtask

    // Export fixed counters for merging across independent runs.
    task automatic report_protocol(input int file);
        for (int age = 1; age <= 35; age++) begin
            $fdisplay(file, "busy_cycle/%0d %0d", age, observed_busy[age]);
            $fdisplay(file, "busy_start/%0d %0d", age, observed_busy_start[age]);
            for (int address = 0; address < 16; address++)
                $fdisplay(file, "busy_write/%0d/%0d %0d", age, address, observed_busy_write[age][address]);
        end
        for (int address = 0; address < 4; address++) begin
            $fdisplay(file, "read_address/%0d %0d", address, observed_read_address[address]);
            $fdisplay(file, "done_read/%0d %0d", address, observed_done_read[address]);
        end
        for (int before_fmt = 0; before_fmt < 2; before_fmt++)
            for (int after_fmt = 0; after_fmt < 2; after_fmt++)
                $fdisplay(file, "format_transition/%0d/%0d %0d", before_fmt, after_fmt,
                          observed_format_transition[before_fmt][after_fmt]);
        $fdisplay(file, "latency/36 %0d", observed_latency);
        $fdisplay(file, "done_start %0d", observed_done_start);
    endtask

    // Monitor the same port interval as the next rising-edge preponed samples.
    always @(negedge clk) begin
        #2;
        if (measure_en) begin
            if (verbose) $display("[INFO] TEST=%s SEED=%0d edge=%0d cycle=%0d busy=%b done=%b",
                                  test_id, seed, last_cycles - 1, spec_cycle, busy, done);
            chk_status(busy, exp_busy, "busy", "6.2,7", 1'b0);
            chk_status(done, exp_done, "done", "6.2,7", 1'b0);
            count_protocol();
            if (exp_valid) begin
                chk_read(rd_data, exp_data, 1'b0);
                chk_known(rd_data, 1'b0);
            end
            if (fault == 101) chk_status(exp_busy, !exp_busy, "busy", "6.2", 1'b1);
            if (fault == 102) chk_status(exp_done, !exp_done, "done", "6.2", 1'b1);
            if (fault == 103 && exp_valid) chk_read(exp_data, exp_data ^ 1024'b1, 1'b1);
            if (fault == 104 && exp_valid) chk_known('x, 1'b1);
        end
    end

    // Run one independently reset vector stream and write assertion evidence.
    initial begin
        int rng_seed, rng_initial;
        int corrupt_fd, coverage_fd;
        errors = 0;
        faults_caught = 0;
        last_cycles = 0;
        measure_en = 1'b0;
        rst_n = 1'b0;
        start = 1'b0;
        cfg_bf16 = 1'b0;
        wr_en = 1'b0;
        wr_addr = '0;
        wr_data = '0;
        rd_en = 1'b0;
        rd_addr = '0;
        exp_busy = 1'b0;
        exp_done = 1'b0;
        exp_valid = 1'b0;
        exp_data = '0;
        if (!$value$plusargs("TEST=%s", test_id)) test_id = "T01";
        if (!$value$plusargs("SEED=%d", seed)) seed = 1;
        if (!$value$plusargs("FAULT=%d", fault)) fault = 0;
        rng_seed = seed;
        rng_initial = $urandom(rng_seed);
        verbose = $test$plusargs("VERBOSE");
        $display("[INFO] TEST=%s SEED=%0d FAULT=%0d RNG=%h", test_id, seed, fault, rng_initial);
        if ($test$plusargs("WAVE")) begin
            $dumpfile("pins.vcd");
            $dumpvars(0, clk, rst_n, start, cfg_bf16, wr_en, wr_addr, wr_data,
                      rd_en, rd_addr, busy, done, rd_data);
        end
        vector_fd = $fopen("cycles.txt", "r");
        if (vector_fd === 0) begin
            $display("[FAIL] TEST=%s SEED=%0d cannot open cycles.txt", test_id, seed);
            errors++;
        end else begin
            do begin
                drive_cycle();
            end while (measure_en && last_cycles < MAX_CYCLES);
            $fclose(vector_fd);
        end
        if (last_cycles === 0) errors++;
        @(negedge clk);
        assertion_fd = $fopen("assertions.txt", "w");
        corrupt_fd = $fopen("corrupted_assertions.txt", "w");
        coverage_fd = $fopen("protocol_coverage.txt", "w");
        if (assertion_fd === 0 || corrupt_fd === 0 || coverage_fd === 0) begin
            $display("[FAIL] TEST=%s SEED=%0d cannot write verification counters", test_id, seed);
            errors++;
        end else begin
            protocol_checker.report(assertion_fd);
            corrupt_checker.report(corrupt_fd);
            report_protocol(coverage_fd);
            $fclose(assertion_fd);
            $fclose(corrupt_fd);
            $fclose(coverage_fd);
        end
        errors += protocol_checker.failure_count();
        if (fault >= 1 && fault <= 18 && corrupt_checker.failures[fault] === 0) errors++;
        if (fault >= 101 && faults_caught === 0) errors++;
        if (fault !== 0)
            $display("[INFO] FAULT=%0d scoreboard_detections=%0d", fault, faults_caught);

        // Report result
        if (errors === 0) begin
            $display("[PASS] TEST=%s SEED=%0d cycles=%0d", test_id, seed, last_cycles);
            $display("ALL TESTS PASSED");
        end else begin
            $display("TEST FINISHED WITH %0d ERRORS", errors);
        end
        $stop;
    end
endmodule
