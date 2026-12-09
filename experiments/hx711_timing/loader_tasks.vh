// SPDX-License-Identifier: Apache-2.0
// Procedures for the public request/acknowledge nibble loader used by these fixtures.
task ticks(input integer cycles);
    repeat (cycles) @(negedge clk);
endtask

task loader_frame(input integer engine, input [1:0] transport, input [3:0] nibble);
    integer guard;
    begin
        @(negedge clk);
        ui = {nibble, engine[0], transport, ui[0]};
        @(negedge clk);
        ui[0] = ~ui[0];
        guard = 0;
        while (uo[0] !== ui[0]) begin
            ticks(1);
            guard = guard + 1;
            if (guard > 24) $fatal(1,"loader acknowledgement timeout");
        end
    end
endtask

task command(input integer engine, input [1:0] operation, input [7:0] data);
    begin
        loader_frame(engine, 0, data[3:0]);
        loader_frame(engine, 1, data[7:4]);
        loader_frame(engine, 2, {2'b00, operation});
    end
endtask

task load_image(input integer engine, input string filename, input integer size);
    reg [15:0] memory [0:127];
    integer index;
    begin
        if (size < 1 || size > 128) $fatal(1,"bad image length");
        $readmemh(filename, memory, 0, size-1);
        command(engine, 3, 0);
        command(engine, 3, 2);
        command(engine, 0, 0);
        for (index=0; index<size; index=index+1) begin
            command(engine, 1, memory[index][7:0]);
            command(engine, 2, memory[index][15:8]);
        end
        if (uo[7] !== 0) $fatal(1,"image load fault");
    end
endtask

task configure(input integer engine,input [15:0] routes);
    integer n;
    begin
        for (n=0; n<4; n=n+1) begin
            command(engine, 1, (routes >> (4*n)) & 15);
            command(engine, 3, 8'h10+n);
        end
        command(engine, 3, 8'h14);
        if (uo[7] !== 0) $fatal(1,"invalid route");
        for (n=0; n<4; n=n+1) begin
            loader_frame(engine, 3, 2+n);
            if (uo[4:1] !== ((routes >> (4*n)) & 15)) $fatal(1,"route readback");
        end
    end
endtask
