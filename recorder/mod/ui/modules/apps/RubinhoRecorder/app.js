angular.module('beamng.apps').directive('rubinhoRecorder', function () {
  return {
    restrict: 'E',
    scope: {},
    template: `
      <style>
        .rubinho-hud {
          background:rgba(10,16,24,.45); color:white; padding:5px 10px; border-radius:6px;
          font:14px/1.3 Roboto,sans-serif; text-shadow:0 1px 3px #000,0 0 5px #000;
          transition:background .2s;
        }
        .rubinho-hud.driving { background:rgba(10,16,24,.16) }
        .rubinho-hud:hover, .rubinho-hud.editing { background:rgba(10,16,24,.89) }
        .rubinho-hud .rh-row { display:flex; gap:6px; align-items:center }
        .rubinho-hud .rh-title { justify-content:space-between; font-size:11px; letter-spacing:.8px }
        .rubinho-hud .rh-title b { color:#ffc15c; font-size:12px }
        .rubinho-hud .rh-title select {
          min-width:0; height:19px; color:#ffca76; font:600 12px Roboto,sans-serif;
          border:1px solid #ffbf5780; border-radius:4px; background:#141a22;
        }
        .rubinho-hud .rh-title span { white-space:nowrap }
        .rubinho-hud .rh-status { margin:5px 0 7px; font-weight:600 }
        .rubinho-hud .rh-status span { color:#ff6559; margin-right:5px }
        .rubinho-hud button {
          color:white; font:600 13px Roboto,sans-serif; text-shadow:inherit; cursor:pointer;
          background:rgba(20,25,32,.32); border:1px solid #ffffff50; border-radius:4px;
          flex:1; padding:6px 0; text-transform:capitalize;
        }
        .rubinho-hud.driving:not(:hover) button { background:transparent; border-color:#ffffff30 }
        .rubinho-hud button:disabled { cursor:default; opacity:.65 }
        .rubinho-hud button.rh-record { color:#ffca76; border-color:#ffbf5780 }
        .rubinho-hud .rh-modes { display:flex; gap:3px; flex:none }
        .rubinho-hud button.rh-mode { flex:none; padding:3px 6px; font-size:12px }
        .rubinho-hud button.rh-mode[aria-pressed="true"] {
          color:#ffca76; border-color:#ffbf57; box-shadow:inset 0 -2px #ffbf57; opacity:1;
        }
        .rubinho-hud button:not(:disabled):hover { background:#ffffff30 }
        .rubinho-hud button.rh-driver {
          text-transform:none; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
          padding:2px 3px; border:0; background:none; opacity:1; text-align:left; min-width:0;
        }
        .rubinho-hud input {
          box-sizing:border-box; width:100%; height:27px; padding:3px 6px; margin:4px 0 6px;
          color:white; background:#141a22; border:1px solid #ffc15c; border-radius:4px;
        }
      </style>
      <div class="rubinho-hud" ng-class="{driving: lap.status === 'ready' || lap.status === 'timing', editing: editing}">
        <div ng-show="!editing">
          <div class="rh-row rh-title">
            <b ng-if="!lap.choices">{{lap.course || 'RUBINHO'}}</b>
            <select ng-if="lap.choices" ng-disabled="!lap.editable" aria-label="Track layout"
              ng-model="lap.course" ng-options="item.label as item.label for item in lap.choices"
              ng-change="chooseLayout()">
              <option value="" disabled>Choose a layout</option>
            </select>
            <span>{{lap.publish ? 'AUTO UPLOAD' : 'PRIVATE'}}</span>
          </div>
          <div class="rh-row">
            <button class="rh-driver" ng-click="edit()" ng-disabled="!lap.editable" title="Edit driver name">
              <span ng-if="lap.editable">✎</span> {{lap.driver || 'Set driver name'}}
            </button>
            <div class="rh-modes" role="group" aria-label="Recording mode">
              <button class="rh-mode" ng-click="setMode(false)" ng-disabled="!lap.editable"
                aria-pressed="{{!lap.continuous}}" title="Stop after one complete lap">One Lap</button>
              <button class="rh-mode" ng-click="setMode(true)" ng-disabled="!lap.editable"
                aria-pressed="{{lap.continuous}}" title="Start a new lap at every finish">Continuous</button>
            </div>
          </div>
          <div class="rh-status"><span ng-if="lap.status === 'timing'">●</span>{{lap.label}}<small ng-if="lap.saved"> · {{lap.saved}} saved</small></div>
          <div class="rh-row">
            <button ng-repeat="action in actions" ng-click="run(action)"
              ng-class="{'rh-record': action === 'record'}">{{action === 'cancel' && lap.continuous ? 'Stop' : action}}</button>
          </div>
        </div>
        <div ng-show="editing">
          <div>{{error || (lap.custom ? 'Custom driver for new laps' : 'Driver name for new laps')}}</div>
          <input type="text" aria-label="Driver name" ng-model="draft" ng-keydown="key($event)" autocomplete="off">
          <div class="rh-row">
            <button class="rh-record" ng-click="save(draft)">Save</button>
            <button ng-click="save('')" title="Use BeamNG name">Auto</button>
            <button ng-click="close()">Cancel</button>
          </div>
        </div>
      </div>`,
    link: function (scope, element) {
      const load = "extensions.load('rubinhoRecorder') extensions.rubinhoRecorder."
      const input = element[0].querySelector('input')
      scope.lap = { status: 'offline', label: 'Native recorder ready' }
      scope.actions = ['record', 'cancel', 'restart']
      scope.chooseLayout = () => {
        const choice = scope.lap.choices.find(item => item.label === scope.lap.course)
        if (choice && /^[a-z]+$/.test(choice.layout)) {
          bngApi.engineLua(load + "chooseLayout('" + choice.layout + "')")
        }
      }
      scope.setMode = continuous => {
        if (!scope.lap.editable || continuous === scope.lap.continuous) return
        // Callback requests need a single Lua expression. refresh() already loaded the extension.
        bngApi.engineLua('extensions.rubinhoRecorder.setContinuous(' + continuous + ')', result => {
          if (result !== 'ok') scope.$evalAsync(() => { scope.lap.label = result || 'Could not change mode' })
        })
      }
      scope.run = action => {
        if (scope.actions.includes(action)) bngApi.engineLua(load + "command('" + action + "')")
      }
      scope.edit = () => {
        scope.draft = scope.lap.driver || ''
        scope.error = ''
        scope.editing = true
        requestAnimationFrame(() => { if (scope.editing) { input.focus(); input.select() } })
      }
      scope.close = () => {
        input.blur()
        scope.editing = false
      }
      scope.key = event => {
        event.stopPropagation()
        if (event.key === 'Enter' && !event.isComposing) scope.save(scope.draft)
        if (event.key === 'Escape') scope.close()
      }
      scope.save = value => {
        const name = value.trim()
        if (Array.from(name).length > 80 || /[\p{C}\p{Z}]/u.test(name.replace(/ /g, ''))) {
          scope.error = 'Use up to 80 printable characters'
          return
        }
        bngApi.engineLua('extensions.rubinhoRecorder.setDriver(' + bngApi.serializeToLua(name) + ')', result => {
          scope.$evalAsync(() => {
            if (result === 'ok') scope.close()
            else scope.error = result || 'Could not save driver name'
          })
        })
      }
      scope.$on('$destroy', scope.close)
      scope.$on('RubinhoStatus', (_, data) => scope.$evalAsync(() => {
        scope.lap = data
        if (scope.editing && !data.editable) scope.close()
      }))
      bngApi.engineLua(load + 'refresh()')
    }
  }
})
