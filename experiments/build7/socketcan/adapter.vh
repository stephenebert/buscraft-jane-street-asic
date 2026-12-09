// SPDX-License-Identifier: Apache-2.0
// The peer queues one real serial request at a time. Its retry uses the
// saved frame, without asking the guest or touching the chip's loader.
task exchange;
    integer rc, operation, length;
    reg [63:0] data;
    begin
        $display("READY");
        $fflush();
        rc = $fscanf(32'h80000000,"%d %d %b",operation,length,data);
        if (rc != 3) $fatal(1,"adapter input");
        case (operation)
          0: contend(0,length,data);
          1: begin
              contend(1,length,data);
              if (lost_bus) begin
                  #(18*BIT_PS);
                  contend(0,length,data);
              end else local_frame(0,1);
          end
          2: begin
              local_frame(1,0);
              local_frame(0,1);
          end
          default: $fatal(1,"bad operation");
        endcase
        #(18*BIT_PS);
        $fflush(trace);
        $display("DONE");
        $fflush();
    end
endtask
