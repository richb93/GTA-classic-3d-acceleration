/* Only the GPU command stream is replayed. Cached textures might have
   been evicted by later commands, including within the same frame. */
static int replay_scene(float fraction) {
    lastTexture=-1;
    if(!video_clear())return 0;
    for (U i=0;i<used;i++){
        Command *c=&commands[i];
        if (!c->vertices) continue; /* Only the map position was needed. */
        Slot *s=&slots[c->slot];
        /* A reference at or after the most recent upload is still
           resident. Older references may have been evicted or rebound. */
        if (i>=residentFrom[c->slot] ||
            (s->src==c->src && s->pal==c->pal && s->sprite_id==c->sprite &&
            s->changes==c->changes && s->w==c->w && s->h==c->h && s->cut==c->cut))
            use_texture(c->slot);
        else {
            if(!bind_tex(c->src,c->w,c->h,c->cut,c->sprite,c->changes,c->pal,c->copy))return 0;
            c->slot=(unsigned short)boundSlot;
        }
        for(U j=0;j<c->vertices;j++) {
            __builtin_memcpy(&v[j].sow,c->uvw[j],sizeof(c->uvw[j]));
            copy_float(&v[j].oow,&c->uvw[j][2]);
        }
        apply_pose(&poses[history].pos[i],c->previous,c->vertices,fraction);
        emit(c->vertices==4);
    }
    return composite(1);
}
/* Keep one continuous presentation deadline across game ticks. Slow
   machines skip surplus draws. Never queue a burst to repay old frames. */
static double wait_swap(double due) {
    double now=clock_ms();
    U polls=0;
    while(now<due && now>=tickStart && !tick_due() && ++polls<65536u) {
        if ((polls&31u)==0) {pump();if(!timed)break;Sleep(0);}
        now=clock_ms();
    }
    return now;
}
static void motion_present(void) {
    double now=wait_swap(target);
    /* A focus change during a pacing wait invalidates both the pending
       buffer and the replay list even if the display is already back. */
    if(!timed)return;
    pending=0;
    if(!video_swap(vsync_enabled())){reset_motion();return;}
    ++renderFrames;
    nextSwap=interval ? target+interval : now;
    if (!sceneReady || !used || !can_smooth()) return;
    double last=now;
    while (!tick_due()) {
        now=clock_ms();
        if (now<tickStart || now>=tickStart+GAME_STEP) break;
        if (interval && nextSwap<now-interval) nextSwap=now;
        double due=interval ? nextSwap : now;
        if (due>=tickStart+GAME_STEP || now+drawCost>=tickStart+GAME_STEP) break;
        /* Do not spin forever on a stopped counter or re-submit an
           identical timestamp to a very fast driver. */
        if (!interval && now<=last) {
            now=wait_swap(last+0.01);
            if (!timed || now<=last || tick_due()) break;
            due=now;
        }
        pump();
        if (!timed || tick_due()) break;
        double estimate=now+drawCost;
        if (!replay_scene(phase_at(due>estimate?due:estimate))) {
            reset_motion();
            if(dxFault)return;
            stop_level("video interpolated frame failed. For diagnostics set LogFile=1 under [General] in the game INI.");
            return;
        }
        double done=clock_ms();
        if (done>=now && done-now<100.0) drawCost=done-now;
        last=wait_swap(due);
        if(!timed)return;
        if(!video_swap(vsync_enabled())){reset_motion();return;}
        ++renderFrames;++extraFrames;
        nextSwap=interval ? due+interval : last;
        if (last<=now && !interval) break;
    }
}
