<script setup>
import { homeCopy } from './home-copy.js'
const props = defineProps({ english: Boolean })
const copy = homeCopy[props.english ? 'en' : 'zh']
const trunk = 'M220 46 C217 84 238 116 228 164'
const cameraAdapter = trunk + ' C265 166 273 207 314 202'
const cameraLink = 'M314 202 C361 202 406 231 442 255'
const speakerRoute = trunk + ' C189 167 170 137 131 145 S95 136 71 117'
const displayTrunk = trunk + ' C218 205 185 239 206 274'
const priceTagHost = displayTrunk + ' C194 282 179 303 159 313'
const bluetoothLink = 'M159 313 C140 315 111 329 85 350'
const ethernetLink = 'M206 274 C258 273 253 350 325 350'
const displayLink = 'M325 350 C325 394 371 402 424 402'
const displayRoute = displayTrunk + ethernetLink.replace('M206 274', '') + displayLink.replace('M325 350', '')

// Match the organic node outline in spinal-cord/runtime/nerve_scan.html.
function nodeMembrane(radius) {
  return `M0 ${-radius} C${radius} ${-radius}, ${radius * 1.2} ${radius * .55}, ${radius * .45} ${radius * .86}
    C${-radius * .45} ${radius * 1.26}, ${-radius * 1.14} ${radius * .3}, ${-radius * .86} ${-radius * .48}
    Q${-radius * .62} ${-radius} 0 ${-radius} Z`
}

</script>
<template>
    <figure class="signal-figure">
      <svg class="neural-map" viewBox="0 -46 490 501" role="img" aria-labelledby="neural-title">
        <title id="neural-title">{{ copy.diagram }}</title>
        <defs>
          <radialGradient id="neural-glow">
            <stop stop-color="#70ba93" stop-opacity=".24"/>
            <stop offset="1" stop-color="#70ba93" stop-opacity="0"/>
          </radialGradient>
          <linearGradient id="neural-fiber" x2="1" y2="1">
            <stop stop-color="#d3ffc8"/>
            <stop offset=".55" stop-color="#70bf99"/>
            <stop offset="1" stop-color="#315c50"/>
          </linearGradient>
          <filter id="neural-bloom" x="-100%" y="-100%" width="300%" height="300%">
            <feGaussianBlur stdDeviation="5"/>
          </filter>
        </defs>
        <ellipse cx="226" cy="222" rx="185" ry="215" fill="url(#neural-glow)"/>
        <g class="neural-contours">
          <path d="M125 366 C51 272 92 141 171 80 S355 77 397 171"/>
          <path d="M146 394 C79 344 67 281 78 221 S133 80 203 60"/>
          <path d="M319 372 C412 320 431 248 407 190"/>
        </g>
        <rect class="neural-remote-area" x="287" y="313" width="188" height="132" rx="14"/>
        <g class="neural-branches">
          <path :d="cameraAdapter"/>
          <g class="neural-radio" aria-hidden="true">
            <path d="M327 193 Q333 200 330 209 M332 188 Q341 199 337 213 M337 183 Q350 198 344 217"/>
            <path d="M426 240 Q422 245 422 251 M422 235 Q416 242 416 252 M418 230 Q410 239 410 253"/>
          </g>
          <path :d="speakerRoute"/>
          <path class="neural-network" :d="ethernetLink"/>
          <path class="neural-usb" :d="displayLink"/>
          <path class="neural-usb" d="M131 145 C103 145 87 133 71 117"/>
          <path :d="priceTagHost"/>
          <g class="neural-radio" aria-hidden="true">
            <path d="M150 308 Q146 314 150 322 M144 306 Q138 315 144 325 M96 337 Q101 341 101 348 M100 332 Q108 339 108 348"/>
          </g>
          <path d="M239 121 Q273 118 294 96 T335 84 M220 344 Q244 370 221 407"/>
        </g>
        <path class="neural-sheath" d="M220 46 C208 83 249 122 228 168 S184 235 205 283 S233 347 207 417"/>
        <g class="neural-bundle">
          <path d="M219 46 C202 82 245 126 225 167 S177 234 200 284 S233 350 202 418"/>
          <path d="M220 46 C223 86 240 116 233 164 S187 229 208 279 S226 361 211 417"/>
          <path d="M220 46 C217 84 238 116 228 164 S184 234 206 284 S231 352 207 417"/>
          <path d="M220 46 C210 95 247 136 222 178 S194 239 213 289 S216 376 207 417"/>
          <path d="M219 46 C227 89 223 112 232 149 S177 239 201 289 S241 344 213 415"/>
        </g>
        <g class="neural-brain">
          <path class="brain-silhouette" d="M219 37 C207 42 191 37 188 27 C176 24 172 11 177 1 C174 -9 182 -19 192 -21 C197 -33 211 -36 220 -28 C230 -35 243 -32 248 -22 C258 -21 267 -12 265 -2 C273 8 268 23 256 26 C251 36 234 40 225 34 L223 46 L217 46 Z"/>
          <path class="brain-folds" d="M220 -28 C216 -18 223 -13 220 -3 S216 15 223 24 M180 -1 C186 -7 192 -7 198 -3 C207 2 211 -5 207 -11 C200 -14 200 -21 205 -26 M187 24 C185 15 192 9 199 11 C204 13 207 19 204 25 M224 -11 C231 -10 237 -14 236 -22 M262 0 C253 -6 247 4 239 1 C230 -2 228 8 233 13 C241 19 250 12 253 19 M231 26 C236 31 247 31 251 25"/>
        </g>
        <g class="neural-labels">
          <text x="281" y="9">{{ copy.agent }}</text>
          <g class="topology-node" transform="translate(71 117)" aria-hidden="true">
            <path class="topology-membrane" :d="nodeMembrane(14)"/>
            <path class="topology-glyph" d="M2 12c3-1 5.2-4 8-4l2 1 2-1c2.8 0 5 3 8 4-2.8 2.7-5.8 4.5-10 4.5S4.8 14.7 2 12Z M3 12h18" transform="translate(-10 -10) scale(.8333)"/>
          </g>
          <text x="71" y="93" text-anchor="middle">{{ copy.speaker }}</text>
          <g class="topology-node" transform="translate(442 255)" aria-hidden="true">
            <path class="topology-membrane" :d="nodeMembrane(14)"/>
            <path class="topology-glyph" d="M2 12s3.7-6 10-6 10 6 10 6-3.7 6-10 6-10-6-10-6Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z" transform="translate(-10 -10) scale(.8333)"/>
          </g>
          <text x="436" y="287" text-anchor="middle">{{ copy.camera }}</text>
          <g class="topology-node" transform="translate(314 202)" aria-hidden="true">
            <path class="topology-membrane" :d="nodeMembrane(14)"/>
            <path class="topology-glyph" d="M9 3H5v4m10-4h4v4m0 10v4h-4M5 17v4h4 M8 8h8v8H8z" transform="translate(-10 -10) scale(.8333)"/>
          </g>
          <text x="314" y="178" text-anchor="middle">{{ copy.hub }}</text>
          <text class="neural-link-label" x="384" y="192" text-anchor="middle">{{ copy.wireless }}</text>
          <text class="neural-link-label" x="109" y="165" text-anchor="middle">{{ copy.usb }}</text>
          <text class="neural-link-label" x="260" y="290">{{ copy.ethernet }}</text>
          <g class="topology-node" transform="translate(325 350)" aria-hidden="true">
            <path class="topology-membrane" :d="nodeMembrane(17)"/>
            <path class="topology-glyph" d="M-8 -6 H8 V4 H-8 Z M-8 4 L-11 8 H11 L8 4 M-3 7 H3"/>
          </g>
          <text x="305" y="337">{{ copy.remote }}</text>
          <text class="neural-link-label" x="351" y="382">{{ copy.usb }}</text>
          <g class="topology-node" transform="translate(424 402)" aria-hidden="true">
            <path class="topology-membrane" :d="nodeMembrane(14)"/>
            <path class="topology-glyph" d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z M8 22h8m-4-4v4 M5 14l4-5 4 4 3-2 3 3" transform="translate(-10 -10) scale(.8333)"/>
          </g>
          <text x="424" y="430" text-anchor="middle">{{ copy.display }}</text>
          <text x="188" y="229" text-anchor="end">{{ copy.spinal }}</text>
          <text class="neural-link-label" x="119" y="315" text-anchor="middle">{{ copy.bluetooth }}</text>
          <g class="topology-node" transform="translate(85 350)" aria-hidden="true">
            <path class="topology-membrane" :d="nodeMembrane(14)"/>
            <path class="topology-glyph" d="M-8 -6 H8 V6 H-8 Z M-4 -2 H4 M-4 2 H2"/>
          </g>
          <text x="85" y="378" text-anchor="middle">{{ copy.priceTag }}</text>
          <rect class="neural-tag-card" x="36" y="387" width="98" height="40" rx="5"/>
        </g>
        <g class="neural-demo" aria-hidden="true">
          <circle class="neural-request" r="4">
            <animateMotion :path="cameraAdapter" keyPoints="0;1;1" keyTimes="0;.09;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </circle>
          <circle class="neural-response" r="5">
            <animateMotion :path="cameraAdapter" keyPoints="1;1;0;0" keyTimes="0;.27;.37;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </circle>
          <g class="neural-radio-request">
            <path d="M-9 -6 Q-5 0 -9 6 M-3 -9 Q3 0 -3 9 M3 -12 Q11 0 3 12"/>
            <animateMotion :path="cameraLink" rotate="auto" keyPoints="0;0;1;1" keyTimes="0;.09;.16;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </g>
          <g class="neural-radio-response">
            <path d="M9 -6 Q5 0 9 6 M3 -9 Q-3 0 3 9 M-3 -12 Q-11 0 -3 12"/>
            <animateMotion :path="cameraLink" rotate="auto" keyPoints="1;1;0;0" keyTimes="0;.20;.27;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </g>
          <circle class="neural-speaking" r="5">
            <animateMotion :path="speakerRoute" keyPoints="0;0;1;1" keyTimes="0;.46;.59;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </circle>
          <circle class="neural-rendering" r="5">
            <animateMotion :path="displayRoute" keyPoints="0;0;1;1" keyTimes="0;.82;.91;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </circle>
          <circle class="neural-camera-flash" cx="442" cy="255" r="19"/>
          <ellipse class="neural-understanding" cx="220" cy="4" rx="39" ry="30"/>
          <g class="neural-thought">
            <rect x="11" y="-19" width="151" height="57" rx="10"/>
            <path d="M162 1 L173 9 L162 17"/>
            <text x="23" y="3">{{ copy.detected }}</text>
            <text x="23" y="24">{{ copy.price }}</text>
          </g>
          <g class="neural-camera-product">
            <rect x="352" y="291" width="124" height="26" rx="6"/>
            <text x="414" y="309" text-anchor="middle">{{ copy.swap }}</text>
          </g>
          <g class="neural-sound">
            <path d="M51 110 Q43 117 51 124 M45 105 Q31 117 45 129 M91 110 Q99 117 91 124 M97 105 Q111 117 97 129"/>
          </g>
          <g class="neural-announcement">
            <rect x="16" y="179" width="160" height="44" rx="7"/>
            <text x="28" y="197">{{ copy.announced }}</text>
            <text x="28" y="214">{{ copy.newPrice }}</text>
          </g>
          <circle class="neural-tag-request" r="4">
            <animateMotion :path="priceTagHost" keyPoints="0;0;1;1" keyTimes="0;.68;.74;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </circle>
          <g class="neural-bluetooth">
            <path d="M-9 -6 Q-5 0 -9 6 M-3 -9 Q3 0 -3 9 M3 -12 Q11 0 3 12"/>
            <animateMotion :path="bluetoothLink" rotate="auto" keyPoints="0;0;1;1" keyTimes="0;.74;.79;1" calcMode="linear" dur="15s" repeatCount="indefinite"/>
          </g>
          <g class="neural-tag-old">
            <text x="85" y="403">{{ copy.oldProduct }}</text>
            <text x="85" y="420">¥18.00</text>
          </g>
          <g class="neural-tag-new">
            <text x="85" y="403">{{ copy.newProduct }}</text>
            <text x="85" y="420">¥15.90</text>
          </g>
          <g class="neural-picture">
            <rect x="382" y="350" width="80" height="37" rx="4"/>
            <text x="422" y="366" text-anchor="middle">{{ copy.newProduct }}</text>
            <text x="422" y="381" text-anchor="middle">¥15.90</text>
          </g>
        </g>
      </svg>
    </figure>
</template>
