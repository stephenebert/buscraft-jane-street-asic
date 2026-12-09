`timescale 1ns/1ps
// Constructive public-pin replay for docs/firmware-capability-experiment-plan.md.
// No DUT hierarchy access, force, internal-state initialization or host action
// after START. Every case begins at reset and loads the same 64-word program
// through the actual TT request-toggle loader, independent of the future input.
// This bench demonstrates achievability only; it does not prove a lower bound.
module firmware_capability_tb;
    reg clk=0, rst_n=0, ena=1;
    reg [7:0] ui_in=0;
    reg [1:0] host_command_bits=0;
    reg host_request=0;
    reg [3:0] external_inputs=4'h8;
    wire [7:0] uo_out,uio_out,uio_oe;
    wire [3:0] resolved_protocol =
        (uio_out[7:4] & uio_oe[7:4]) |
        (external_inputs & ~uio_oe[7:4]);
    wire [7:0] uio_in={resolved_protocol,uio_out[3],host_command_bits,host_request};
    tt_um_stephen_ebert_protocol dut(
        .ui_in(ui_in),.uo_out(uo_out),.uio_in(uio_in),
        .uio_out(uio_out),.uio_oe(uio_oe),.ena(ena),.clk(clk),.rst_n(rst_n));
    always #25 clk=~clk;

    reg [15:0] program_words[0:63];
    reg [7:0] launched_data;
    reg [1:0] launched_command;
    reg launched_request, launched_ack;
    integer variant,pattern,phase_index,phase_before_e0,edge_number,address;
    integer host_acknowledgments,program_commits,guard,ignored,observations;
    integer cases_passed=0,late_deadline_misses=0,expected_value;
    time start_edge_time,e0_time,launch_return_time;
    string output_dir,variant_name,program_path,vcd_path;

    task host_command(input [1:0] command,input [7:0] data);
        begin
            @(negedge clk); host_command_bits=command; ui_in=data;
            // A full core period of bundled-data setup precedes the toggle.
            @(negedge clk); host_request=~host_request; guard=0;
            while(uio_out[3]!==host_request) begin
                @(negedge clk); guard=guard+1;
                if(guard>12) $fatal(1,"public loader ACK timeout");
            end
            host_acknowledgments=host_acknowledgments+1;
            if(uo_out[7:6]!==0) $fatal(1,"public loader/execution error");
        end
    endtask

    task prepare_program(input integer which);
        integer i;
        begin
            for(i=0;i<64;i=i+1) program_words[i]=16'h0000;
            program_words[0]=16'h1000; // OUT 0: identical initial output latches
            program_words[1]=16'hb004; // DIR 4: P2 driven, fresh P0/P1 inputs
            program_words[2]=which==1 ? 16'h2006 : 16'h2005; // WAIT 6 or 5
            if(which==2) begin
                // Single-input control: at e2 inspect P0, at e3 write P2.
                program_words[3]=16'hc106; // JPIN P0=1 ->6
                program_words[4]=16'hf002; // SET P2=0
                program_words[5]=16'h3005; // hold result without releasing OE
                program_words[6]=16'hf006; // SET P2=1
                program_words[7]=16'h3007;
            end else begin
                // Two decisions then a constant SET. Paths have equal depth.
                program_words[3]=16'hc10a; // JPIN P0=1 ->10
                program_words[4]=16'hc148; // P0=0: JPIN P1=1 ->8
                program_words[5]=16'hf002; // 00: SET P2=0
                program_words[6]=16'h3006;
                program_words[8]=16'hf006; // 01: SET P2=1
                program_words[9]=16'h3009;
                program_words[10]=16'hc14e; // P0=1: JPIN P1=1 ->14
                program_words[11]=16'hf006; // 10: SET P2=1
                program_words[12]=16'h300c;
                program_words[14]=16'hf002; // 11: SET P2=0
                program_words[15]=16'h300f;
            end
        end
    endtask

    initial begin
        if(!$value$plusargs("OUT_DIR=%s",output_dir))
            $fatal(1,"OUT_DIR required");
        observations=$fopen({output_dir,"/observations.csv"},"w");
        if(!observations) $fatal(1,"cannot open observations file");
        $fdisplay(observations,
          "variant,pattern_p1p0,phase_before_e0_ns,start_ack_edge_ns,e0_ns,edge,time_ns,response_value,response_enable,all_protocol_enables,expected,host_acknowledgments,program_commits,status");
        if($value$plusargs("VCD=%s",vcd_path)) begin
            $dumpfile(vcd_path);$dumpvars(0,firmware_capability_tb);
        end
        for(variant=0;variant<3;variant=variant+1) begin
            if(variant==0) variant_name="xor_e4";
            else if(variant==1) variant_name="xor_delayed_e5";
            else variant_name="single_bit_e3";
            prepare_program(variant);
            program_path={output_dir,"/",variant_name,".hex"};
            $writememh(program_path,program_words);
            for(pattern=0;pattern<4;pattern=pattern+1) begin
                for(phase_index=0;phase_index<3;phase_index=phase_index+1) begin
                    phase_before_e0=10+15*phase_index; // 10,25,40ns before e0
                    @(negedge clk);
                    rst_n=0;host_request=0;host_command_bits=0;ui_in=0;
                    external_inputs=4'h8; // common prior values, P1/P0=00
                    host_acknowledgments=0;program_commits=0;
                    repeat(4) @(negedge clk);
                    rst_n=1;
                    host_command(0,0);
                    for(address=0;address<64;address=address+1) begin
                        host_command(1,program_words[address][7:0]);
                        host_command(2,program_words[address][15:8]);
                        program_commits=program_commits+1;
                    end
                    host_command(3,1); // START, final host operation of case
                    launch_return_time=$time;
                    // ACK is first observed at the falling edge immediately
                    // following its acceptance rising edge. First instruction
                    // executes on the next rising edge after this ACK edge.
                    start_edge_time=launch_return_time-25;
                    e0_time=start_edge_time+7*50;
                    launched_data=ui_in;launched_command=host_command_bits;
                    launched_request=host_request;launched_ack=uio_out[3];
                    if(host_acknowledgments!=130 || program_commits!=64 || uo_out[7:4]!==1)
                        $fatal(1,"public START/load accounting");
                    #(e0_time-$time-phase_before_e0);
                    if(uio_oe[7:4]!==4 || uio_out[6]!==0 ||
                       external_inputs!==8 || uo_out[7:4]!==1)
                        $fatal(1,"pre-input armed state was not common/prepared");
                    // Fresh assignment is chosen only now. A value equal to
                    // the prior input still belongs to the four-case obligation.
                    external_inputs={2'b10,pattern[1:0]};
                    expected_value=variant==2 ? pattern[0] : pattern[0]^pattern[1];
                    #(e0_time-$time+1);
                    for(edge_number=0;edge_number<=5;edge_number=edge_number+1) begin
                        if(edge_number>0) #50;
                        if(ui_in!==launched_data || host_command_bits!==launched_command ||
                           host_request!==launched_request || uio_out[3]!==launched_ack ||
                           host_acknowledgments!=130 || program_commits!=64)
                            $fatal(1,"host activity after launch");
                        if(uio_oe[7:4]!==4 || uo_out[7:4]!==1)
                            $fatal(1,"slot output-enable/status failure");
                        if((variant==0 && edge_number<4) ||
                           (variant==1 && edge_number<5) ||
                           (variant==2 && edge_number<3)) begin
                            if(uio_out[6]!==0) $fatal(1,"unexpected early output");
                        end else if(uio_out[6]!==expected_value[0])
                            $fatal(1,"achiever failed variant%0d pattern%0d edge%0d",variant,pattern,edge_number);
                        if(variant==1 && edge_number==4 && uio_out[6]!==expected_value[0])
                            late_deadline_misses=late_deadline_misses+1;
                        $fdisplay(observations,"%s,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                            variant_name,pattern,phase_before_e0,start_edge_time,e0_time,
                            edge_number,$time,uio_out[6],uio_oe[6],uio_oe[7:4],expected_value,
                            host_acknowledgments,program_commits,uo_out[7:4]);
                    end
                    cases_passed=cases_passed+1;
                    $display("PASS case variant=%s pattern_p1p0=%02b phase_before_e0_ns=%0d host_acks=%0d words=%0d e0_ns=%0d",
                        variant_name,pattern[1:0],phase_before_e0,host_acknowledgments,program_commits,e0_time);
                end
            end
        end
        if(cases_passed!=36 || late_deadline_misses!=6)
            $fatal(1,"case coverage or delayed negative control missing");
        $fclose(observations);
        $display("PASS firmware_capability_public_replay cases=%0d edge_observations=%0d delayed_e4_misses=%0d",
            cases_passed,cases_passed*6,late_deadline_misses);
        $finish;
    end
endmodule
